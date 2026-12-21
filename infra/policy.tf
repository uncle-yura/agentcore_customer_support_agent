resource "aws_bedrockagentcore_policy_engine" "support" {
  name        = local.policy_engine_name
  description = "Enforce support tool access and the per-operation refund limit."
}

resource "aws_bedrockagentcore_policy" "support" {
  # AgentCore accepts one Cedar statement per policy; the template separates them with blank lines.
  for_each = {
    for index, statement in split("\n\n", trimspace(file("${path.module}/../policy/support.cedar.tftpl"))) :
    ["read_order", "read_customer", "allow_refund", "deny_over_limit"][index] => statement
  }

  name             = "${local.policy_name}_${each.key}"
  policy_engine_id = aws_bedrockagentcore_policy_engine.support.policy_engine_id
  validation_mode  = "FAIL_ON_ANY_FINDINGS"

  definition {
    cedar {
      statement = templatestring(each.value, {
        gateway_arn       = aws_bedrockagentcore_gateway.support.gateway_arn
        account_id        = var.account_id
        runtime_role_name = aws_iam_role.runtime.name
      })
    }
  }

  depends_on = [
    aws_bedrockagentcore_gateway_target.reads,
    aws_bedrockagentcore_gateway_target.refund,
  ]
}
