variable "account_id" {
  type = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "Use the dedicated 12-digit AWS sandbox account ID."
  }
}

variable "region" {
  type    = string
  default = "eu-west-2"
  validation {
    condition     = can(regex("^[a-z]{2}-[a-z]+-[0-9]+$", var.region))
    error_message = "Use an AWS commercial region such as eu-west-2."
  }
}

variable "availability_zones" {
  type = list(string)
  validation {
    condition = (
      length(var.availability_zones) == 2 &&
      length(toset(var.availability_zones)) == 2 &&
      alltrue([for zone in var.availability_zones : can(regex("^${var.region}[a-z]$", zone))])
    )
    error_message = "Use two distinct availability zones in the selected region."
  }
}

variable "vpc_cidr" {
  type    = string
  default = "10.42.0.0/16"
  validation {
    condition     = can(cidrnetmask(var.vpc_cidr)) && can(regex("/(16|17|18|19|20)$", var.vpc_cidr))
    error_message = "Use an IPv4 VPC CIDR between /16 and /20 so each subnet is between /24 and /28."
  }
}

variable "budget_amount_usd" {
  type = number
  validation {
    condition     = var.budget_amount_usd > 0 && var.budget_amount_usd == floor(var.budget_amount_usd)
    error_message = "Use a positive whole-dollar monthly sandbox budget."
  }
}

variable "budget_email" {
  type = string
  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.budget_email))
    error_message = "Supply the designated sandbox budget email address."
  }
}

variable "gateway_target_roles" {
  type    = set(string)
  default = []
  validation {
    condition = alltrue([
      for arn in var.gateway_target_roles :
      can(regex("^arn:aws:iam::${var.account_id}:role/agentops-sandbox/[A-Za-z0-9+=,.@_-]+$", arn))
    ])
    error_message = "Gateway targets must be exact IAM role ARNs in the sandbox account under /agentops-sandbox/."
  }
}

variable "runner_task_definition_arn" {
  type    = string
  default = null
  validation {
    condition = var.runner_task_definition_arn == null ? true : can(regex(
      "^arn:aws:ecs:${var.region}:${var.account_id}:task-definition/agentops-staging-runner:[1-9][0-9]*$",
      var.runner_task_definition_arn,
    ))
    error_message = "Pin a specific revision of the staging runner task definition in the sandbox account."
  }
}

variable "workloads" {
  type = object({
    domain                   = string
    acm_certificate_arn      = string
    ingress_cidrs            = set(string)
    oidc_issuer              = string
    oidc_client_id           = string
    postgres_engine_version  = string
    final_snapshot           = bool
    cpu_architecture         = string
    workload_ca_pem          = string
    enable_ecs_bootstrap     = optional(bool, false)
    allowed_models           = optional(list(object({ provider = string, model = string })), [])
    openai_origin            = optional(string)
    desired_count            = number
    image_digests            = map(string)
    secret_arns              = map(map(string))
    temporal_namespace       = string
    workload_tls_server_name = string
    private_egress_group_id  = optional(string)
    private_egress_proxy     = optional(string)
  })
  default = null
  validation {
    condition = var.workloads == null ? true : (
      can(regex("^[a-z0-9]([a-z0-9.-]*[a-z0-9])$", var.workloads.domain)) &&
      can(regex("^arn:aws:acm:[a-z0-9-]+:[0-9]{12}:certificate/[a-z0-9-]+$", var.workloads.acm_certificate_arn)) &&
      can(regex("^https://[a-z0-9][a-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._/-]+)?$", var.workloads.oidc_issuer)) &&
      length(var.workloads.oidc_client_id) > 0 &&
      can(regex("^17\\.[0-9]+$", var.workloads.postgres_engine_version)) &&
      contains(["ARM64", "X86_64"], var.workloads.cpu_architecture) &&
      contains([0, 1, 2], var.workloads.desired_count) &&
      (var.workloads.desired_count == 0 || var.workloads.enable_ecs_bootstrap) &&
      length(var.workloads.ingress_cidrs) > 0 &&
      alltrue([for cidr in var.workloads.ingress_cidrs : can(cidrnetmask(cidr)) && cidr != "0.0.0.0/0"]) &&
      alltrue([for digest in values(var.workloads.image_digests) : can(regex("^sha256:[0-9a-f]{64}$", digest))]) &&
      alltrue(flatten([for references in values(var.workloads.secret_arns) : [
        for arn in values(references) : can(regex("^arn:aws:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[A-Za-z0-9/_+=.@-]+$", arn))
      ]])) &&
      can(regex("^[a-z0-9-]{1,64}$", var.workloads.temporal_namespace)) &&
      can(regex("^[a-z0-9][a-z0-9.-]+$", var.workloads.workload_tls_server_name)) &&
      ((var.workloads.private_egress_group_id == null) == (var.workloads.private_egress_proxy == null))
    )
    error_message = "Supply reviewed HTTPS/OIDC, bounded ingress, digest images, approved secret references, distinct workload configuration and a paired egress proxy."
  }
}

variable "deployment" {
  type = object({
    repository_subject      = string
    state_bucket            = string
    state_kms_key           = string
    migration_task_arn      = string
    migration_execution_arn = string
  })
  default = null
}

variable "audit" {
  type = object({
    archive_bucket = string
    state_bucket   = string
    alert_email    = string
    retention_days = number
    exporter = optional(object({
      database_secret = string
      public_key_pem  = string
      start_schedule  = optional(bool, false)
    }))
  })
  default = null
}
