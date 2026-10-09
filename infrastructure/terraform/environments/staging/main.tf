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
  archive_bucket     = try(var.audit.archive_bucket, null)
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

module "workloads" {
  count          = var.workloads == null ? 0 : 1
  source         = "../../modules/workloads"
  name           = local.name
  region         = var.region
  account_id     = var.account_id
  production     = false
  network        = module.network.placement
  repositories   = module.ecr.repository_urls
  role_arns      = module.iam.role_arns
  config         = var.workloads
  runner_role_id = module.iam.runner_role_id
  alb_log_bucket = one(module.audit[*].load_balancer_log_bucket)
}

output "workload_endpoints" {
  value = one(module.workloads[*].endpoints)
}

output "workload_guardrails" {
  value = one(module.workloads[*].guardrails)
}

module "deployment" {
  count      = var.deployment == null ? 0 : 1
  source     = "../../modules/deployment"
  account_id = var.account_id
  region     = var.region
  name       = local.name
  config     = var.deployment
}

output "github_deployment_roles" {
  value = one(module.deployment[*].roles)
}

module "audit" {
  count      = var.audit == null ? 0 : 1
  source     = "../../modules/audit"
  name       = local.name
  account_id = var.account_id
  region     = var.region
  exporter = var.audit.exporter == null || var.workloads == null ? null : merge(var.audit.exporter, {
    image           = "${module.ecr.repository_urls["migration"]}@${var.workloads.image_digests["migration"]}"
    private_subnets = values(module.network.placement.private_subnets)
    security_group  = module.network.placement.task_security_group_ids["audit"]
    cluster_arn     = "arn:aws:ecs:${var.region}:${var.account_id}:cluster/${local.name}"
    cpu_arch        = var.workloads.cpu_architecture
  })
  config = var.audit == null ? null : merge(var.audit, { state_prefix = "staging/terraform.tfstate" })
}

output "audit_archive" {
  value = one(module.audit[*].archive)
}
