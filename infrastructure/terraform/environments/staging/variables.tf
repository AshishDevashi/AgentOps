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
