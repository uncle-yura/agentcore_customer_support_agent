resource "aws_bedrockagentcore_agent_runtime" "support" {
  agent_runtime_name = local.runtime_name
  role_arn           = aws_iam_role.runtime.arn
  platform_version   = "V1"

  agent_runtime_artifact {
    code_configuration {
      entry_point = ["opentelemetry-instrument", "main.py"]
      runtime     = "PYTHON_3_13"

      code {
        s3 {
          bucket = aws_s3_object.runtime.bucket
          prefix = aws_s3_object.runtime.key
        }
      }
    }
  }

  network_configuration {
    network_mode = "PUBLIC"
  }

  authorizer_configuration {
    custom_jwt_authorizer {
      discovery_url   = "https://${aws_cognito_user_pool.support.endpoint}/.well-known/openid-configuration"
      allowed_clients = [aws_cognito_user_pool_client.buyer.id]
      allowed_scopes  = aws_cognito_resource_server.runtime.scope_identifiers
    }
  }

  request_header_configuration {
    request_header_allowlist = ["Authorization"]
  }

  lifecycle_configuration {
    idle_runtime_session_timeout = 60
    max_lifetime                 = 300
  }

  environment_variables = {
    SUPPORT_REGION                       = local.region
    SUPPORT_MODEL_ID                     = local.model_id
    SUPPORT_GATEWAY_URL                  = aws_bedrockagentcore_gateway.support.gateway_url
    SUPPORT_MEMORY_ID                    = aws_bedrockagentcore_memory.support.id
    SUPPORT_COGNITO_ISSUER               = "https://${aws_cognito_user_pool.support.endpoint}"
    SUPPORT_COGNITO_CLIENT               = aws_cognito_user_pool_client.buyer.id
    SUPPORT_BUCKET                       = aws_s3_bucket.project.id
    SUPPORT_GUARDRAIL_ID                 = aws_bedrock_guardrail.support.guardrail_id
    SUPPORT_GUARDRAIL_VERSION            = aws_bedrock_guardrail_version.support.version
    AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT = "true"
    UNIFIED_TRACES_DESTINATION_ENABLED   = "true"
    OTEL_LOGS_EXPORTER                   = "none"
  }

  depends_on = [aws_s3_object.fixture, aws_iam_role_policy.runtime, aws_bedrockagentcore_gateway_target.reads, aws_bedrockagentcore_gateway_target.refund, aws_bedrockagentcore_policy.support, aws_bedrockagentcore_memory_strategy.preferences, aws_bedrock_guardrail_version.support]
}

resource "aws_cloudwatch_log_group" "runtime" {
  for_each          = toset([local.endpoint_name, "support-agent-default"])
  name              = "/aws/bedrock-agentcore/runtimes/${aws_bedrockagentcore_agent_runtime.support.agent_runtime_id}-${each.key}"
  retention_in_days = 3
}

resource "aws_bedrockagentcore_agent_runtime_endpoint" "smoke" {
  agent_runtime_id      = aws_bedrockagentcore_agent_runtime.support.agent_runtime_id
  agent_runtime_version = aws_bedrockagentcore_agent_runtime.support.agent_runtime_version
  name                  = local.endpoint_name

  depends_on = [aws_cloudwatch_log_group.runtime]
}

output "runtime_arn" {
  value = aws_bedrockagentcore_agent_runtime.support.agent_runtime_arn
}

output "runtime_endpoint_name" {
  value = aws_bedrockagentcore_agent_runtime_endpoint.smoke.name
}


output "runtime_log_group" {
  value = aws_cloudwatch_log_group.runtime[local.endpoint_name].name
}

output "project_bucket" {
  value = aws_s3_bucket.project.id
}
