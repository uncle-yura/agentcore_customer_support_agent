locals {
  gateway_name       = "${var.project_name}-gateway"
  policy_engine_name = "${replace(var.project_name, "-", "_")}_policy_engine"
  policy_name        = "support_tool_access"
  read_tools = {
    get_order = {
      argument    = "order_id"
      prefix      = "orders"
      target_name = "support-orders"
      description = "Look up an order's status, recorded delay reason, and estimated delivery date by order ID."
    }
    get_customer = {
      prefix      = "customers"
      target_name = "support-customers"
      description = "Look up the authenticated buyer's own synthetic support profile. Takes no arguments."
    }
  }
}


resource "aws_bedrockagentcore_gateway" "support" {
  name            = local.gateway_name
  role_arn        = aws_iam_role.gateway.arn
  authorizer_type = "AWS_IAM"
  protocol_type   = "MCP"

  policy_engine_configuration {
    arn  = aws_bedrockagentcore_policy_engine.support.policy_engine_arn
    mode = "ENFORCE"
  }

  depends_on = [aws_iam_role_policy.gateway]
}

resource "aws_bedrockagentcore_gateway_target" "refund" {
  name               = "support-refunds"
  gateway_identifier = aws_bedrockagentcore_gateway.support.gateway_id
  description        = "Record one simulated refund for a verified synthetic customer order."

  credential_provider_configuration {
    gateway_iam_role {}
  }

  metadata_configuration {
    allowed_request_headers = ["x-support-invocation-id", "x-support-actor-id"]
  }

  target_configuration {
    mcp {
      lambda {
        lambda_arn = aws_lambda_function.refund.arn

        tool_schema {
          inline_payload {
            name        = "refund_customer"
            description = "Record one simulated USD refund per customer order. Amount is integer cents."

            input_schema {
              type = "object"
              property {
                name        = "order_id"
                type        = "string"
                description = "Order ID as a lowercase UUID."
                required    = true
              }

              property {
                name        = "amount_cents"
                type        = "integer"
                description = "Refund amount in integer USD cents."
                required    = true
              }
            }
          }
        }
      }
    }
  }
}

resource "aws_bedrockagentcore_gateway_target" "reads" {
  for_each           = local.read_tools
  name               = each.value.target_name
  gateway_identifier = aws_bedrockagentcore_gateway.support.gateway_id
  description        = each.value.description

  credential_provider_configuration {
    gateway_iam_role {}
  }

  metadata_configuration {
    allowed_request_headers = ["x-support-invocation-id", "x-support-actor-id"]
  }

  target_configuration {
    mcp {
      lambda {
        lambda_arn = aws_lambda_function.reads[each.key].arn

        tool_schema {
          inline_payload {
            name        = each.key
            description = each.value.description

            input_schema {
              type = "object"
              dynamic "property" {
                for_each = each.key == "get_order" ? [each.value.argument] : []
                content {
                  name        = property.value
                  type        = "string"
                  description = "The provided ID as a lowercase UUID."
                  required    = true
                }
              }
            }
          }
        }
      }
    }
  }
}

output "gateway_url" {
  value = aws_bedrockagentcore_gateway.support.gateway_url
}

output "gateway_id" {
  value = aws_bedrockagentcore_gateway.support.gateway_id
}

output "gateway_target_ids" {
  value = { for tool, target in aws_bedrockagentcore_gateway_target.reads : tool => target.target_id }
}
