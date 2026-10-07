variable "name" {
  type = string
}

variable "account_id" {
  type = string
}

variable "region" {
  type = string
}

variable "repository_arns" {
  type = list(string)
}

variable "gateway_target_roles" {
  type = set(string)
}

variable "runner_task_definition_arn" {
  type     = string
  nullable = true
}

locals {
  cluster_arn = "arn:aws:ecs:${var.region}:${var.account_id}:cluster/${var.name}"
  runner_launch_statement = {
    Effect    = "Allow"
    Action    = "ecs:RunTask"
    Resource  = var.runner_task_definition_arn
    Condition = { ArnEquals = { "ecs:cluster" = local.cluster_arn } }
  }
  task_trust = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = var.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:ecs:${var.region}:${var.account_id}:*" }
      }
    }]
  })
}

resource "aws_iam_role" "task" {
  for_each           = toset(["control", "launcher", "gateway", "runner-bootstrap"])
  name               = "${var.name}-${each.key}"
  assume_role_policy = local.task_trust
}

resource "aws_iam_role" "execution" {
  name               = "${var.name}-execution"
  assume_role_policy = local.task_trust
}

resource "aws_iam_role_policy" "execution" {
  name = "pull-agentops-images-and-publish-task-logs"
  role = aws_iam_role.execution.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Effect   = "Allow"
        Action   = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
        Resource = [for arn in var.repository_arns : arn if endswith(arn, "/runner")]
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:${var.region}:${var.account_id}:log-group:/agentops/${var.name}/runner:log-stream:*"
      }
    ]
  })
}

resource "aws_iam_role_policy" "gateway" {
  count = length(var.gateway_target_roles) == 0 ? 0 : 1
  name  = "assume-approved-sandbox-roles"
  role  = aws_iam_role.task["gateway"].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["sts:AssumeRole", "sts:TagSession", "sts:SetSourceIdentity"]
      Resource = sort(tolist(var.gateway_target_roles))
    }]
  })
}

resource "aws_iam_role_policy" "launcher" {
  count = var.runner_task_definition_arn == null ? 0 : 1
  name  = "launch-pinned-runner"
  role  = aws_iam_role.task["launcher"].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      local.runner_launch_statement,
      {
        Effect   = "Allow"
        Action   = "ecs:DescribeTasks"
        Resource = "arn:aws:ecs:${var.region}:${var.account_id}:task/${var.name}/*"
      },
      {
        Effect    = "Allow"
        Action    = "ecs:StopTask"
        Resource  = "arn:aws:ecs:${var.region}:${var.account_id}:task/${var.name}/*"
        Condition = { StringEquals = { "aws:ResourceTag/AgentOpsManaged" = "runner" } }
      },
      {
        Effect    = "Allow"
        Action    = "ecs:TagResource"
        Resource  = "arn:aws:ecs:${var.region}:${var.account_id}:task/${var.name}/*"
        Condition = { StringEquals = { "ecs:CreateAction" = "RunTask", "aws:RequestTag/AgentOpsManaged" = "runner" } }
      },
      {
        Effect    = "Allow"
        Action    = "iam:PassRole"
        Resource  = [aws_iam_role.task["runner-bootstrap"].arn, aws_iam_role.execution.arn]
        Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
      }
    ]
  })
}

# The bootstrap task signs an identity proof. It has no identity permissions.
output "role_arns" {
  value = merge(
    { for name, role in aws_iam_role.task : name => role.arn },
    { execution = aws_iam_role.execution.arn },
  )
}

output "runner_role_id" {
  value = aws_iam_role.task["runner-bootstrap"].unique_id
}
