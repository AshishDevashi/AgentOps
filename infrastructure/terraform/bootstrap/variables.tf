variable "account_id" {
  type = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "Use the dedicated 12-digit AWS account ID."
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

variable "bucket_name" {
  type = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{5,49}[a-z0-9]$", var.bucket_name))
    error_message = "Choose a unique state bucket name with 7 to 51 lowercase letters, digits, or hyphens."
  }
}
