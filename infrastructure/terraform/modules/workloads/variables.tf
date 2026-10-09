variable "name" {
  type = string
}

variable "region" {
  type = string
}

variable "account_id" {
  type = string
}

variable "production" {
  type = bool
}

variable "network" {
  type = object({
    vpc_id                  = string
    public_subnets          = map(string)
    private_subnets         = map(string)
    task_security_group_ids = map(string)
  })
}

variable "repositories" {
  type = map(string)
}

variable "role_arns" {
  type = map(string)
}

variable "config" {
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
  validation {
    condition = (
      can(regex("^[a-z0-9]([a-z0-9.-]*[a-z0-9])$", var.config.domain)) &&
      can(regex("^arn:aws:acm:[a-z0-9-]+:[0-9]{12}:certificate/[a-z0-9-]+$", var.config.acm_certificate_arn)) &&
      can(regex("^https://[a-z0-9][a-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._/-]+)?$", var.config.oidc_issuer)) &&
      length(var.config.oidc_client_id) > 0 &&
      can(regex("^17\\.[0-9]+$", var.config.postgres_engine_version)) &&
      contains(["ARM64", "X86_64"], var.config.cpu_architecture) &&
      contains([0, 1, 2], var.config.desired_count) &&
      (var.config.desired_count == 0 || var.config.enable_ecs_bootstrap) &&
      length(var.config.ingress_cidrs) > 0 &&
      alltrue([for cidr in var.config.ingress_cidrs : can(cidrnetmask(cidr)) && cidr != "0.0.0.0/0"]) &&
      alltrue([for digest in values(var.config.image_digests) : can(regex("^sha256:[0-9a-f]{64}$", digest))]) &&
      alltrue(flatten([for references in values(var.config.secret_arns) : [
        for arn in values(references) : can(regex("^arn:aws:secretsmanager:[a-z0-9-]+:[0-9]{12}:secret:[A-Za-z0-9/_+=.@-]+$", arn))
      ]])) &&
      can(regex("^[a-z0-9-]{1,64}$", var.config.temporal_namespace)) &&
      can(regex("^[a-z0-9][a-z0-9.-]+$", var.config.workload_tls_server_name)) &&
      ((var.config.private_egress_group_id == null) == (var.config.private_egress_proxy == null))
    )
    error_message = "Supply reviewed HTTPS/OIDC, bounded ingress, digest images, approved secret references, distinct workload configuration and a paired egress proxy."
  }
}

variable "runner_role_id" {
  type = string
}

variable "alb_log_bucket" {
  type    = string
  default = null
}
