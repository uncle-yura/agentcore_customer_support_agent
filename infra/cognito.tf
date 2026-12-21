resource "aws_cognito_user_pool" "support" {
  name = local.runtime_name

  admin_create_user_config {
    allow_admin_create_user_only = true
  }
}

resource "aws_cognito_user_pool_domain" "support" {
  domain       = "${var.project_name}-${var.account_id}-${local.region}"
  user_pool_id = aws_cognito_user_pool.support.id
}

resource "aws_cognito_resource_server" "runtime" {
  identifier   = "support-agent"
  name         = "Support Agent Runtime"
  user_pool_id = aws_cognito_user_pool.support.id

  scope {
    scope_name        = "invoke"
    scope_description = "Invoke the synthetic support agent"
  }
}

resource "aws_cognito_user_pool_client" "buyer" {
  name                                 = "support-buyer"
  user_pool_id                         = aws_cognito_user_pool.support.id
  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = concat(["openid"], tolist(aws_cognito_resource_server.runtime.scope_identifiers))
  callback_urls                        = [var.cognito_callback_url]
  supported_identity_providers         = ["COGNITO"]
  prevent_user_existence_errors        = "ENABLED"
  explicit_auth_flows                  = ["ALLOW_REFRESH_TOKEN_AUTH"]
  access_token_validity                = 10

  token_validity_units {
    access_token = "minutes"
  }
}

output "cognito_authorize_url" {
  value = "https://${aws_cognito_user_pool_domain.support.domain}.auth.${local.region}.amazoncognito.com/oauth2/authorize"
}

output "cognito_token_url" {
  value = "https://${aws_cognito_user_pool_domain.support.domain}.auth.${local.region}.amazoncognito.com/oauth2/token"
}

output "cognito_user_pool_id" {
  value = aws_cognito_user_pool.support.id
}

output "cognito_client_id" {
  value = aws_cognito_user_pool_client.buyer.id
}
