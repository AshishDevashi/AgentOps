variable "exporter" {
  type = object({
    image           = string
    database_secret = string
    public_key_pem  = string
    private_subnets = list(string)
    security_group  = string
    cluster_arn     = string
    cpu_arch        = string
    start_schedule  = bool
  })
  default = null
}

locals {
  export_enabled = var.exporter != null ? { archive = var.exporter } : {}
  export_log     = "/agentops/${var.name}/archive"
}

resource "aws_cloudwatch_log_group" "exporter" {
  for_each          = local.export_enabled
  name              = local.export_log
  retention_in_days = 30
}

resource "aws_iam_role" "execution" {
  for_each           = local.export_enabled
  name               = "${var.name}-audit-execution"
  assume_role_policy = aws_iam_role.exporter.assume_role_policy
}

resource "aws_iam_role_policy" "execution" {
  for_each = local.export_enabled
  name     = "fetch-archive-image-and-login"
  role     = aws_iam_role.execution[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*" },
      {
        Effect   = "Allow"
        Action   = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
        Resource = "arn:aws:ecr:${var.region}:${var.account_id}:repository/${var.name}/migration"
      },
      { Effect = "Allow", Action = "secretsmanager:GetSecretValue", Resource = each.value.database_secret },
      {
        Effect   = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"],
        Resource = "arn:aws:logs:${var.region}:${var.account_id}:log-group:${local.export_log}:log-stream:*"
      }
    ]
  })
}

resource "aws_ecs_task_definition" "exporter" {
  for_each                 = local.export_enabled
  family                   = "${var.name}-audit-exporter"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.execution[each.key].arn
  task_role_arn            = aws_iam_role.exporter.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = each.value.cpu_arch
  }
  container_definitions = jsonencode([{
    name    = "audit-exporter", image = each.value.image, essential = true, readonlyRootFilesystem = true
    command = ["python", "audit_archive.py", "publish"]
    environment = [
      { name = "AGENTOPS_ENVIRONMENT", value = "archive" },
      { name = "AGENTOPS_AUDIT_ACCOUNT", value = var.account_id },
      { name = "AGENTOPS_AUDIT_BUCKET", value = var.config.archive_bucket },
      { name = "AGENTOPS_AUDIT_SIGNING_KEY", value = aws_kms_key.signing.arn },
      { name = "AGENTOPS_AUDIT_ENCRYPTION_KEY", value = aws_kms_key.archive.arn },
      { name = "AGENTOPS_AUDIT_PUBLIC_KEY_PEM", value = each.value.public_key_pem }
    ]
    secrets = [{ name = "AGENTOPS_ARCHIVE_DSN", valueFrom = each.value.database_secret }]
    logConfiguration = {
      logDriver = "awslogs"
      options   = { awslogs-group = local.export_log, awslogs-region = var.region, awslogs-stream-prefix = "daily" }
    }
  }])
  lifecycle {
    precondition {
      condition = (
        can(regex("^${var.account_id}\\.dkr\\.ecr\\.${var.region}\\.amazonaws\\.com/${var.name}/migration@sha256:[0-9a-f]{64}$", each.value.image)) &&
        can(regex("^arn:aws:secretsmanager:${var.region}:${var.account_id}:secret:[A-Za-z0-9/_+=.@-]+$", each.value.database_secret)) &&
        startswith(each.value.public_key_pem, "-----BEGIN PUBLIC KEY-----")
      )
      error_message = "Use the reviewed audit image digest, exact archive login secret and pinned public key."
    }
  }
  depends_on = [aws_iam_role_policy.execution, aws_iam_role_policy.exporter, aws_cloudwatch_log_group.exporter]
}

locals {
  schedule_group_arn = "arn:aws:scheduler:${var.region}:${var.account_id}:schedule-group/${var.name}-audit"
}

resource "aws_scheduler_schedule_group" "archive" {
  for_each = local.export_enabled
  name     = "${var.name}-audit"
}

resource "aws_iam_role" "scheduler" {
  for_each = local.export_enabled
  name     = "${var.name}-audit-scheduler"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow", Principal = { Service = "scheduler.amazonaws.com" }, Action = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = var.account_id, "aws:SourceArn" = local.schedule_group_arn } }
    }]
  })
}

resource "aws_iam_role_policy" "scheduler" {
  for_each = local.export_enabled
  name     = "run-fixed-archive-task"
  role     = aws_iam_role.scheduler[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = "ecs:RunTask"
        Resource  = aws_ecs_task_definition.exporter[each.key].arn
        Condition = { ArnEquals = { "ecs:cluster" = each.value.cluster_arn } }
      },
      {
        Effect    = "Allow"
        Action    = "iam:PassRole"
        Resource  = [aws_iam_role.exporter.arn, aws_iam_role.execution[each.key].arn]
        Condition = { StringEquals = { "iam:PassedToService" = "ecs-tasks.amazonaws.com" } }
      }
    ]
  })
}

resource "aws_scheduler_schedule" "archive" {
  for_each            = local.export_enabled
  name                = "checkpoint"
  group_name          = aws_scheduler_schedule_group.archive[each.key].name
  schedule_expression = "cron(15 2 * * ? *)"
  state               = each.value.start_schedule ? "ENABLED" : "DISABLED"
  flexible_time_window { mode = "OFF" }
  target {
    arn      = each.value.cluster_arn
    role_arn = aws_iam_role.scheduler[each.key].arn
    ecs_parameters {
      task_definition_arn = aws_ecs_task_definition.exporter[each.key].arn
      launch_type         = "FARGATE"
      platform_version    = "1.4.0"
      task_count          = 1
      network_configuration {
        subnets          = each.value.private_subnets
        security_groups  = [each.value.security_group]
        assign_public_ip = false
      }
    }
    retry_policy {
      maximum_retry_attempts       = 0
      maximum_event_age_in_seconds = 60
    }
  }
  depends_on = [aws_iam_role_policy.scheduler]
}
