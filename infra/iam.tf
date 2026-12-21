locals {
  agentcore_arn = "arn:aws:bedrock-agentcore:${local.region}:${var.account_id}"
  log_group_arn = "arn:aws:logs:${local.region}:${var.account_id}:log-group:/aws/bedrock-agentcore/runtimes/${local.runtime_name}-*"
}

data "aws_bedrock_inference_profile" "support" {
  inference_profile_id = local.model_id
}

resource "aws_iam_role" "runtime" {
  name = "${var.project_name}-runtime-${local.region}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "bedrock-agentcore.amazonaws.com" }
      Condition = {
        StringEquals = { "aws:SourceAccount" = var.account_id }
        ArnLike      = { "aws:SourceArn" = "${local.agentcore_arn}:*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "runtime" {
  name = "runtime-access"
  role = aws_iam_role.runtime.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "bedrock:InvokeModel"
        Resource = data.aws_bedrock_inference_profile.support.inference_profile_arn
      },
      {
        Effect   = "Allow"
        Action   = "bedrock:InvokeModel"
        Resource = [for model in data.aws_bedrock_inference_profile.support.models : model.model_arn]
        Condition = {
          StringEquals = {
            "bedrock:InferenceProfileArn" = data.aws_bedrock_inference_profile.support.inference_profile_arn
          }
        }
      },
      {
        Effect   = "Allow"
        Action   = "bedrock:ApplyGuardrail"
        Resource = aws_bedrock_guardrail.support.guardrail_arn
      },
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = ["${aws_s3_bucket.project.arn}/artifacts/runtime-*.zip", "${aws_s3_bucket.project.arn}/customers/*.json"]
      },
      {
        Effect   = "Allow"
        Action   = "bedrock-agentcore:InvokeGateway"
        Resource = aws_bedrockagentcore_gateway.support.gateway_arn
      },
      {
        Effect   = "Allow"
        Action   = ["bedrock-agentcore:CreateEvent", "bedrock-agentcore:ListEvents"]
        Resource = aws_bedrockagentcore_memory.support.arn
        Condition = {
          StringLike = { "bedrock-agentcore:actorId" = "????????-????-????-????-????????????" }
        }
      },
      {
        # The SDK probes older session layouts even when initializing a new session.
        Effect   = "Allow"
        Action   = "bedrock-agentcore:ListEvents"
        Resource = aws_bedrockagentcore_memory.support.arn
        Condition = {
          StringEquals = {
            "bedrock-agentcore:actorId" = ["agent_default", "session_$${bedrock-agentcore:sessionId}"]
          }
        }
      },
      {
        Effect   = "Allow"
        Action   = "bedrock-agentcore:RetrieveMemoryRecords"
        Resource = aws_bedrockagentcore_memory.support.arn
        Condition = {
          StringLike = { "bedrock-agentcore:namespacePath" = replace(local.memory_namespace_template, "{actorId}", "????????-????-????-????-????????????") }
        }
      },
      {
        Effect   = "Allow"
        Action   = "logs:DescribeLogStreams"
        Resource = local.log_group_arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${local.log_group_arn}:log-stream:*"
      },
      {
        Effect = "Allow"
        Action = [
          "xray:PutTraceSegments",
          "xray:PutTelemetryRecords",
          "xray:GetSamplingRules",
          "xray:GetSamplingTargets",
        ]
        Resource = "*"
      },
      {
        # CloudWatch Logs does not support resource-level IAM scope for PutResourcePolicy.
        Effect   = "Allow"
        Action   = "logs:PutResourcePolicy"
        Resource = "*"
      }
    ]
  })
}


resource "aws_iam_role_policy" "gateway" {
  name = "invoke-support-tools"
  role = aws_iam_role.gateway.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "lambda:InvokeFunction"
        Resource = concat([for function in aws_lambda_function.reads : function.arn], [aws_lambda_function.refund.arn])
      },
      {
        Effect   = "Allow"
        Action   = "bedrock-agentcore:GetPolicyEngine"
        Resource = aws_bedrockagentcore_policy_engine.support.policy_engine_arn
      },
      {
        Effect = "Allow"
        Action = ["bedrock-agentcore:AuthorizeAction", "bedrock-agentcore:PartiallyAuthorizeActions"]
        Resource = [
          aws_bedrockagentcore_policy_engine.support.policy_engine_arn,
          "${local.agentcore_arn}:gateway/${local.gateway_name}-*"
        ]
      }
    ]
  })
}

resource "aws_iam_role_policy" "tools" {
  for_each = local.read_tools
  name     = "read-fixtures-and-log"
  role     = aws_iam_role.tools[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.project.arn}/${each.value.prefix}/*"
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.tools[each.key].arn}:log-stream:*"
      }
    ]
  })
}

resource "aws_iam_role_policy" "refund" {
  name = "read-orders-create-refund-records"
  role = aws_iam_role.refund.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.project.arn}/orders/*"
      },
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.project.arn}/refunds/*"
      },
      {
        Effect   = "Allow"
        Action   = "s3:PutObject"
        Resource = "${aws_s3_bucket.project.arn}/refunds/*"
        Condition = {
          StringEquals = { "s3:if-none-match" = "*" }
        }
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.refund.arn}:log-stream:*"
      }
    ]
  })
}

resource "aws_iam_role" "gateway" {
  name = "${var.project_name}-gateway-${local.region}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "bedrock-agentcore.amazonaws.com" }
      Condition = {
        StringEquals = { "aws:SourceAccount" = var.account_id }
        ArnLike      = { "aws:SourceArn" = "${local.agentcore_arn}:gateway/${local.gateway_name}-*" }
      }
    }]
  })
}

resource "aws_iam_role" "tools" {
  for_each = local.read_tools
  name     = "${var.project_name}-${each.value.target_name}-${local.region}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role" "refund" {
  name = "${var.project_name}-support-refunds-${local.region}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}
