variable "account_id" {
  type        = string
  description = "AWS sandbox account ID; the provider rejects other accounts."

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "Use the 12-digit AWS account ID."
  }
}

variable "deploy_profile" {
  type        = string
  description = "Name of the local AWS CLI profile used by Terraform."

  validation {
    condition     = trimspace(var.deploy_profile) != "" && var.deploy_profile != "default"
    error_message = "Use an explicit named deployment profile other than default."
  }
}


variable "project_name" {
  type        = string
  description = "Agent name unique within this account and Region, used for naming and tagging."

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,22}[a-z0-9]$", var.project_name))
    error_message = "Use 3–24 lowercase letters, digits, or hyphens; start with a letter and end with a letter or digit."
  }
}

variable "fixture_directory" {
  type        = string
  description = "Directory relative to the Terraform root containing customer and order fixtures."
  default     = "../fixtures"
}

variable "cognito_callback_url" {
  type        = string
  description = "Exact redirect URI of the buyer's OAuth client. HTTP is only for localhost testing."
  default     = "http://localhost:3000/callback"
}

locals {
  region        = "us-east-1"
  model_id      = "us.anthropic.claude-haiku-5-5"
  runtime_name  = replace(var.project_name, "-", "_")
  endpoint_name = "smoke"
}
