variable "account_id" { type = string }
variable "region" { type = string }
variable "name" { type = string }

variable "config" {
  type = object({
    repository_subject      = string
    state_bucket            = string
    state_kms_key           = string
    migration_task_arn      = string
    migration_execution_arn = string
  })
  validation {
    condition = (
      can(regex("^[A-Za-z0-9_.-]+(@[0-9]+)?/[A-Za-z0-9_.-]+(@[0-9]+)?$", var.config.repository_subject)) &&
      can(regex("^[a-z][a-z0-9-]{5,49}[a-z0-9]$", var.config.state_bucket)) &&
      can(regex("^arn:aws:kms:${var.region}:${var.account_id}:key/[a-f0-9-]+$", var.config.state_kms_key)) &&
      can(regex("^arn:aws:ecs:${var.region}:${var.account_id}:task-definition/${var.name}-migration:[1-9][0-9]*$", var.config.migration_task_arn)) &&
      var.config.migration_execution_arn == "arn:aws:iam::${var.account_id}:role/${var.name}-pull-migration"
    )
    error_message = "Use exact repository subject, sandbox state key, and dedicated migration revision and role."
  }
}

locals {
  envs       = { plan = "staging-plan", deploy = "staging-deploy" }
  provider   = "arn:aws:iam::${var.account_id}:oidc-provider/token.actions.githubusercontent.com"
  state      = "arn:aws:s3:::${var.config.state_bucket}"
  ecs        = "arn:aws:ecs:${var.region}:${var.account_id}"
  repos      = "arn:aws:ecr:${var.region}:${var.account_id}:repository/${var.name}"
  services   = ["control-api", "web-portal", "workflow-worker", "tool-gateway"]
  ecr_images = concat(local.services, ["runner", "migration", "temporal", "opa", "collector", "prometheus", "tempo", "loki", "grafana", "alertmanager"])
}

resource "aws_iam_role" "github" {
  for_each             = local.envs
  name                 = "${var.name}-github-${each.key}"
  max_session_duration = 3600
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow", Action = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = local.provider }
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${var.config.repository_subject}:environment:${each.value}"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "plan" {
  name = "read-state-and-resource-metadata"
  role = aws_iam_role.github["plan"].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow", Action = "s3:ListBucket", Resource = local.state,
        Condition = { StringEquals = { "s3:prefix" = "staging/terraform.tfstate" } }
      },
      { Effect = "Allow", Action = "s3:GetObject", Resource = "${local.state}/staging/terraform.tfstate" },
      {
        Effect    = "Allow", Action = "kms:Decrypt", Resource = var.config.state_kms_key,
        Condition = { StringEquals = { "kms:ViaService" = "s3.${var.region}.amazonaws.com", "kms:EncryptionContext:aws:s3:arn" = local.state } }
      },
      {
        Effect = "Allow"
        Action = [
          "ec2:DescribeVpcs", "ec2:DescribeVpcAttribute", "ec2:DescribeSubnets", "ec2:DescribeRouteTables",
          "ec2:DescribeSecurityGroups", "ec2:DescribeSecurityGroupRules", "ec2:DescribeInternetGateways",
          "ec2:DescribeVpcEndpoints", "ec2:DescribeFlowLogs", "ec2:DescribeTags",
          "elasticloadbalancing:Describe*", "rds:Describe*", "ecs:Describe*", "ecs:ListTagsForResource",
          "servicediscovery:Get*", "servicediscovery:List*", "ecr:DescribeRepositories", "ecr:ListTagsForResource",
          "logs:DescribeLogGroups", "logs:ListTagsForResource", "budgets:ViewBudget", "iam:GetRole", "iam:GetRolePolicy",
          "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:ListRoleTags", "kms:DescribeKey",
          "kms:GetKeyPolicy", "kms:GetKeyRotationStatus", "kms:ListResourceTags", "cloudtrail:GetTrail", "cloudtrail:GetTrailStatus",
          "cloudtrail:GetEventSelectors", "cloudtrail:ListTags"
        ]
        Resource = "*"
      }
    ]
  })
}

resource "aws_iam_role_policy" "deploy" {
  name = "publish-and-release-reviewed-tasks"
  role = aws_iam_role.github["deploy"].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*" },
      {
        Effect = "Allow",
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:DescribeImages", "ecr:InitiateLayerUpload",
          "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage"
        ]
        Resource = [for image in local.ecr_images : "${local.repos}/${image}"]
      },
      {
        Effect   = "Allow", Action = ["ecs:UpdateService", "ecs:DescribeServices"],
        Resource = [for service in local.services : "${local.ecs}:service/${var.name}/${service}"]
      },
      { Effect = "Allow", Action = "ecs:DescribeTasks", Resource = "${local.ecs}:task/${var.name}/*" },
      {
        Effect    = "Allow", Action = "ecs:RunTask", Resource = var.config.migration_task_arn,
        Condition = { ArnEquals = { "ecs:cluster" = "${local.ecs}:cluster/${var.name}" } }
      },
      {
        Effect    = "Allow", Action = "iam:PassRole", Resource = var.config.migration_execution_arn,
        Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
      }
    ]
  })
}

output "roles" {
  value = { for name, role in aws_iam_role.github : name => role.arn }
}
