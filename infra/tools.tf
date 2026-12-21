locals {
  tool_zips  = { for name in keys(local.read_tools) : name => "${path.module}/../.build/${name}.zip" }
  refund_zip = "${path.module}/../.build/refund_customer.zip"
}


resource "aws_cloudwatch_log_group" "tools" {
  for_each          = local.read_tools
  name              = "/aws/lambda/${var.project_name}-${each.value.target_name}"
  retention_in_days = 3
}


resource "aws_lambda_function" "reads" {
  for_each         = local.read_tools
  function_name    = "${var.project_name}-${each.value.target_name}"
  filename         = local.tool_zips[each.key]
  source_code_hash = filebase64sha256(local.tool_zips[each.key])
  role             = aws_iam_role.tools[each.key].arn
  handler          = "tools.${each.key}.handler"
  runtime          = "python3.13"
  architectures    = ["arm64"]
  memory_size      = 128
  timeout          = 5

  environment {
    variables = {
      SUPPORT_BUCKET = aws_s3_bucket.project.id
    }
  }

  depends_on = [aws_iam_role_policy.tools]
}

resource "aws_cloudwatch_log_group" "refund" {
  name              = "/aws/lambda/${var.project_name}-support-refunds"
  retention_in_days = 3
}


resource "aws_lambda_function" "refund" {
  function_name    = "${var.project_name}-support-refunds"
  filename         = local.refund_zip
  source_code_hash = filebase64sha256(local.refund_zip)
  role             = aws_iam_role.refund.arn
  handler          = "tools.refund_customer.handler"
  runtime          = "python3.13"
  architectures    = ["arm64"]
  memory_size      = 128
  timeout          = 5

  environment {
    variables = {
      SUPPORT_BUCKET = aws_s3_bucket.project.id
    }
  }

  depends_on = [aws_iam_role_policy.refund]
}

output "refund_function_name" {
  value = aws_lambda_function.refund.function_name
}

output "tools_function_names" {
  value = { for tool, function in aws_lambda_function.reads : tool => function.function_name }
}

output "tools_log_groups" {
  value = { for tool, group in aws_cloudwatch_log_group.tools : tool => group.name }
}
