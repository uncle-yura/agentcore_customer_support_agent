locals {
  memory_namespace_template = "/users/{actorId}/preferences/"
}

resource "aws_bedrockagentcore_memory" "support" {
  name                  = "${local.runtime_name}_memory"
  event_expiry_duration = 7
}

resource "aws_bedrockagentcore_memory_strategy" "preferences" {
  name                = "support_preferences"
  memory_id           = aws_bedrockagentcore_memory.support.id
  type                = "USER_PREFERENCE"
  namespace_templates = [local.memory_namespace_template]
}

output "memory_id" {
  value = aws_bedrockagentcore_memory.support.id
}

output "memory_strategy_id" {
  value = aws_bedrockagentcore_memory_strategy.preferences.memory_strategy_id
}
