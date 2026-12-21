resource "aws_bedrock_guardrail" "support" {
  name                      = "${var.project_name}-prompt-attack"
  blocked_input_messaging   = "I can't help with that request."
  blocked_outputs_messaging = "I can't help with that request."

  content_policy_config {
    filters_config {
      type            = "PROMPT_ATTACK"
      input_strength  = "HIGH"
      output_strength = "NONE"
      input_action    = "BLOCK"
      input_enabled   = true
      output_enabled  = false
    }
  }
}

resource "aws_bedrock_guardrail_version" "support" {
  guardrail_arn = aws_bedrock_guardrail.support.guardrail_arn
  description   = "Prompt attack input filter for support agent"

  lifecycle {
    replace_triggered_by = [aws_bedrock_guardrail.support]
  }
}
