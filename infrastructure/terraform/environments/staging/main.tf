provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]
  default_tags {
    tags = {
      Project     = "AgentOps"
      Environment = "staging"
      ManagedBy   = "Terraform"
    }
  }
}

locals {
  name = "agentops-staging"
}

module "network" {
  source             = "../../modules/network"
  name               = local.name
  account_id         = var.account_id
  region             = var.region
  availability_zones = var.availability_zones
  vpc_cidr           = var.vpc_cidr
}

module "ecr" {
  source = "../../modules/ecr"
  name   = local.name
}

module "budget" {
  source      = "../../modules/budget"
  name        = local.name
  amount_usd  = var.budget_amount_usd
  alert_email = var.budget_email
}

module "iam" {
  source                     = "../../modules/iam"
  name                       = local.name
  account_id                 = var.account_id
  region                     = var.region
  repository_arns            = module.ecr.repository_arns
  gateway_target_roles       = var.gateway_target_roles
  runner_task_definition_arn = var.runner_task_definition_arn
}

output "network" {
  value = module.network.placement
}

output "container_repositories" {
  value = module.ecr.repository_urls
}

output "task_role_arns" {
  value = module.iam.role_arns
}
