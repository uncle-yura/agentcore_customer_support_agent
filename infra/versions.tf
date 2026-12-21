terraform {
  required_version = "= 1.17.3"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "= 6.75.0"
    }
  }

  backend "local" {}
}

provider "aws" {
  region              = local.region
  profile             = var.deploy_profile
  allowed_account_ids = [var.account_id]

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = "support-agent"
    }
  }
}
