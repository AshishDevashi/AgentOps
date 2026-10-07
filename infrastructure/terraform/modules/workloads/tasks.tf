locals {
  hosts = {
    gateway   = "gateway.${var.config.workload_tls_server_name}"
    temporal  = "temporal.${var.config.workload_tls_server_name}"
    telemetry = "telemetry.${var.config.workload_tls_server_name}"
  }
  service_specs = {
    control-api     = { group = "service", role = "control", port = 8443, health = "/readyz", minimum = 1, cpu = 512, memory = 1024 }
    web-portal      = { group = "portal", role = "", port = 8443, health = "/livez", minimum = 1, cpu = 256, memory = 512 }
    workflow-worker = { group = "launcher", role = "launcher", port = 0, health = "", minimum = 1, cpu = 512, memory = 1024 }
    tool-gateway    = { group = "gateway", role = "gateway", port = 8443, health = "/livez", minimum = 1, cpu = 512, memory = 1024 }
    temporal        = { group = "temporal", role = "", port = 7233, health = "", minimum = 1, cpu = 1024, memory = 2048 }
    collector       = { group = "telemetry", role = "", port = 4318, health = "", minimum = 1, cpu = 1024, memory = 4096 }
    runner          = { group = "runner", role = "runner-bootstrap", port = 0, health = "", minimum = 0, cpu = 256, memory = 512 }
    migration       = { group = "migration", role = "", port = 0, health = "", minimum = 0, cpu = 256, memory = 512 }
  }
  auxiliary_images = {
    control-api  = ["opa"]
    tool-gateway = ["opa"]
    collector    = ["prometheus", "tempo", "loki", "grafana", "alertmanager"]
  }
  task_images = { for service in keys(local.service_specs) : service => concat([service], lookup(local.auxiliary_images, service, [])) }
  images      = { for name, repo in var.repositories : name => "${repo}@${lookup(var.config.image_digests, name, "")}" }
  http_tls    = toset(["AGENTOPS_TLS_CERT_PEM", "AGENTOPS_TLS_KEY_PEM"])
  required_secrets = {
    control-api = setunion(local.http_tls, [
      "AGENTOPS_CONTROL_DSN", "AGENTOPS_AUDIT_READER_DSN", "AGENTOPS_BFF_SIGNING_KEY", "AGENTOPS_OIDC_CLIENT_SECRET"
    ])
    web-portal = local.http_tls
    workflow-worker = toset([
      "AGENTOPS_WORKER_DSN", "AGENTOPS_WORKER_PROOF_KEY", "AGENTOPS_WORKLOAD_CA_PEM",
      "AGENTOPS_TEMPORAL_CLIENT_CERT_PEM", "AGENTOPS_TEMPORAL_CLIENT_KEY_PEM",
    ])
    tool-gateway = setunion(local.http_tls, [
      "AGENTOPS_GATEWAY_DSN", "AGENTOPS_TOOL_ARGUMENT_KEY", "AGENTOPS_WORKER_PROOF_KEY",
      "AGENTOPS_AWS_TOOL_PROFILES_JSON", "AGENTOPS_WORKLOAD_CA_PEM"
    ], anytrue([for model in var.config.allowed_models : model.provider == "openai_compatible"]) ? ["AGENTOPS_OPENAI_API_KEY"] : [])
    temporal = toset([
      "POSTGRES_PWD", "TEMPORAL_TLS_SERVER_CERT_DATA", "TEMPORAL_TLS_SERVER_KEY_DATA",
      "TEMPORAL_TLS_SERVER_CA_CERT_DATA", "TEMPORAL_TLS_FRONTEND_CERT_DATA",
      "TEMPORAL_TLS_FRONTEND_KEY_DATA", "TEMPORAL_TLS_CLIENT1_CA_CERT_DATA",
    ])
    collector = toset(["AGENTOPS_TLS_CERT_PEM", "AGENTOPS_TLS_KEY_PEM", "GF_SECURITY_ADMIN_PASSWORD"])
    runner    = toset([])
    migration = toset(["AGENTOPS_MIGRATION_DSN"])
  }
  provider_options = merge({
    AGENTOPS_ALLOWED_MODELS = jsonencode(var.config.allowed_models)
  }, var.config.openai_origin == null ? {} : { AGENTOPS_OPENAI_ORIGIN = var.config.openai_origin })
  provider_proxy = var.config.private_egress_proxy == null ? {} : {
    AGENTOPS_EGRESS_PROXY = var.config.private_egress_proxy
  }
  environment = {
    control-api = merge(local.provider_proxy, local.provider_options, {
      AGENTOPS_ENVIRONMENT     = var.production ? "production" : "staging"
      AGENTOPS_WEB_ORIGIN      = "https://${var.config.domain}"
      AGENTOPS_OIDC_ISSUER     = var.config.oidc_issuer
      AGENTOPS_OIDC_CLIENT_ID  = var.config.oidc_client_id
      AGENTOPS_OPA_ORIGIN      = "http://127.0.0.1:8181"
      AGENTOPS_OTLP_ORIGIN     = "https://${local.hosts.telemetry}:4318"
      AGENTOPS_WORKLOAD_CA_PEM = var.config.workload_ca_pem
    })
    workflow-worker = {
      AGENTOPS_ENVIRONMENT           = var.production ? "production" : "staging"
      AGENTOPS_GATEWAY_ORIGIN        = "https://${local.hosts.gateway}:8443"
      AGENTOPS_TEMPORAL_ADDRESS      = "${local.hosts.temporal}:7233"
      AGENTOPS_TEMPORAL_NAMESPACE    = var.config.temporal_namespace
      AGENTOPS_ENABLE_ECS_BOOTSTRAP  = var.config.enable_ecs_bootstrap ? "1" : "0"
      AGENTOPS_ECS_CLUSTER           = "arn:aws:ecs:${var.region}:${var.account_id}:cluster/${var.name}"
      AGENTOPS_RUNNER_TASK           = aws_ecs_task_definition.runner.arn
      AGENTOPS_RUNNER_SUBNETS        = join(",", values(var.network.private_subnets))
      AGENTOPS_RUNNER_SECURITY_GROUP = local.task_groups["runner"]
      AGENTOPS_OTLP_ORIGIN           = "https://${local.hosts.telemetry}:4318"
    }
    tool-gateway = merge(local.provider_proxy, local.provider_options, {
      AGENTOPS_ENVIRONMENT          = var.production ? "production" : "staging"
      AGENTOPS_GATEWAY_MODE         = "sandbox-aws"
      AGENTOPS_GATEWAY_ORIGIN       = "https://${local.hosts.gateway}:8443"
      AGENTOPS_ENABLE_ECS_BOOTSTRAP = var.config.enable_ecs_bootstrap ? "1" : "0"
      AGENTOPS_RUNNER_ROLE_ARN      = var.role_arns["runner-bootstrap"]
      AGENTOPS_RUNNER_ROLE_ID       = var.runner_role_id
      AGENTOPS_OPA_ORIGIN           = "http://127.0.0.1:8181"
      AGENTOPS_OTLP_ORIGIN          = "https://${local.hosts.telemetry}:4318"
    })
    temporal = {
      BIND_ON_IP                         = "0.0.0.0"
      DB                                 = "postgres12"
      DBNAME                             = "temporal"
      VISIBILITY_DBNAME                  = "temporal_visibility"
      POSTGRES_SEEDS                     = module.data.postgres.endpoint
      POSTGRES_USER                      = "temporal"
      SQL_TLS_ENABLED                    = "true"
      SQL_HOST_VERIFICATION              = "true"
      SQL_HOST_NAME                      = module.data.postgres.endpoint
      SQL_CA                             = "/etc/agentops/rds-ca.pem"
      TEMPORAL_TLS_REQUIRE_CLIENT_AUTH   = "true"
      TEMPORAL_TLS_FRONTEND_SERVER_NAME  = local.hosts.temporal
      TEMPORAL_TLS_INTERNODE_SERVER_NAME = local.hosts.temporal
    }
    collector  = {}
    web-portal = {}

    migration = { AGENTOPS_ENVIRONMENT = var.production ? "production" : "staging" }
  }
  logs = { for service in keys(local.service_specs) : service => "/agentops/${var.name}/${service}" }
  trust = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Condition = {
        StringEquals = { "aws:SourceAccount" = var.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:ecs:${var.region}:${var.account_id}:*" }
      }
    }]
  })
}

module "data" {
  source            = "../data"
  name              = var.name
  subnet_ids        = values(var.network.private_subnets)
  security_group_id = aws_security_group.postgres.id
  production        = var.production
  engine_version    = var.config.postgres_engine_version
  final_snapshot    = var.config.final_snapshot
}

resource "aws_ecs_cluster" "main" {
  name = var.name
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_kms_key" "logs" {
  description             = "${var.name} workload logs"
  deletion_window_in_days = 30
  enable_key_rotation     = true
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow", Principal = { AWS = "arn:aws:iam::${var.account_id}:root" },
        Action = "kms:*", Resource = "*"
      },
      {
        Effect   = "Allow", Principal = { Service = "logs.${var.region}.amazonaws.com" },
        Action   = ["kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:DescribeKey"],
        Resource = "*"
        Condition = {
          ArnLike = { "kms:EncryptionContext:aws:logs:arn" = "arn:aws:logs:${var.region}:${var.account_id}:log-group:/agentops/${var.name}/*" }
        }
      }
    ]
  })
}

resource "aws_cloudwatch_log_group" "workloads" {
  for_each          = local.logs
  name              = each.value
  retention_in_days = var.production ? 90 : 30
  kms_key_id        = aws_kms_key.logs.arn
}

resource "aws_iam_role" "execution" {
  for_each           = { for name, spec in local.service_specs : name => spec if name != "runner" }
  name               = "${var.name}-pull-${each.key}"
  assume_role_policy = local.trust
}

resource "aws_iam_role_policy" "execution" {
  for_each = aws_iam_role.execution
  name     = "start-fixed-task"
  role     = each.value.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
      { Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*" },
      {
        Effect   = "Allow"
        Action   = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
        Resource = [for image in local.task_images[each.key] : "arn:aws:ecr:${var.region}:${var.account_id}:repository/${var.name}/${image}"]
      },
      {
        Effect   = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:${var.region}:${var.account_id}:log-group:${local.logs[each.key]}:log-stream:*"
      },
      ], length(lookup(var.config.secret_arns, each.key, {})) == 0 ? [] : [{
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = sort(values(var.config.secret_arns[each.key]))
    }])
  })
}

resource "aws_ecs_task_definition" "service" {
  for_each                 = { for name, spec in local.service_specs : name => spec if name != "runner" }
  family                   = "${var.name}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = tostring(each.value.cpu)
  memory                   = tostring(each.value.memory)
  execution_role_arn       = aws_iam_role.execution[each.key].arn
  task_role_arn            = lookup(var.role_arns, each.value.role, null)
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.config.cpu_architecture
  }
  container_definitions = jsonencode([
    for image in local.task_images[each.key] : merge({
      name                   = image
      image                  = lookup(local.images, image, null)
      essential              = true
      readonlyRootFilesystem = !contains(["prometheus", "tempo", "loki", "grafana", "alertmanager"], image)
      stopTimeout            = 30
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = local.logs[each.key]
          awslogs-region        = var.region
          awslogs-stream-prefix = image
        }
      }
      }, image == each.key ? {
      environment = [for item, value in local.environment[each.key] : { name = item, value = value }]
      secrets = [
        for item, arn in lookup(var.config.secret_arns, each.key, {}) : {
          name = item, valueFrom = arn
        } if item != "GF_SECURITY_ADMIN_PASSWORD"
      ]
      portMappings = each.value.port == 0 ? [] : [{ containerPort = each.value.port, protocol = "tcp" }]
      } : {}, image == "grafana" ? {
      environment = [
        { name = "GF_AUTH_ANONYMOUS_ENABLED", value = "false" },
        { name = "GF_USERS_ALLOW_SIGN_UP", value = "false" },
        { name = "GF_ANALYTICS_REPORTING_ENABLED", value = "false" },
        { name = "GF_ANALYTICS_CHECK_FOR_UPDATES", value = "false" },
      ]
      secrets = [{ name = "GF_SECURITY_ADMIN_PASSWORD", valueFrom = lookup(lookup(var.config.secret_arns, "collector", {}), "GF_SECURITY_ADMIN_PASSWORD", "") }]
      } : {}, image == each.key && each.value.health != "" ? {
      healthCheck = {
        command = [
          "CMD", "python", "-c",
          "import ssl,urllib.request; urllib.request.urlopen('https://127.0.0.1:8443${each.value.health}', context=ssl._create_unverified_context(), timeout=2).close()"
        ]
        interval = 15, timeout = 5, retries = 3, startPeriod = 45
      }
    } : {})
  ])
  lifecycle {
    precondition {
      condition     = alltrue([for name in local.task_images[each.key] : contains(keys(var.config.image_digests), name)])
      error_message = "Every deployed container needs a digest from its exact private ECR repository."
    }
    precondition {
      condition = (
        length(setsubtract(local.required_secrets[each.key], toset(keys(lookup(var.config.secret_arns, each.key, {}))))) == 0 &&
        length(setsubtract(toset(keys(lookup(var.config.secret_arns, each.key, {}))), local.required_secrets[each.key])) == 0
      )
      error_message = "Use exactly the approved secret references for this task. The runner receives none."
    }
  }
  depends_on = [aws_cloudwatch_log_group.workloads, aws_iam_role_policy.execution]
}

locals {
  frontends           = { "control-api" = "control", "web-portal" = "portal" }
  discovery_services  = { "tool-gateway" = "gateway", "temporal" = "temporal", "collector" = "telemetry" }
  deployed_services   = { for name, spec in local.service_specs : name => spec if spec.minimum == 1 }
  replicated_services = toset(["control-api", "web-portal", "tool-gateway"])
}

resource "aws_ecs_service" "private" {
  for_each                           = local.deployed_services
  name                               = each.key
  cluster                            = aws_ecs_cluster.main.id
  task_definition                    = aws_ecs_task_definition.service[each.key].arn
  launch_type                        = "FARGATE"
  platform_version                   = "1.4.0"
  desired_count                      = var.config.desired_count == 0 || (var.production && each.key == "tool-gateway") ? 0 : (var.production && contains(local.replicated_services, each.key) ? 2 : 1)
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  enable_execute_command             = false
  enable_ecs_managed_tags            = true
  propagate_tags                     = "TASK_DEFINITION"

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    assign_public_ip = false
    subnets          = values(var.network.private_subnets)
    security_groups  = [local.task_groups[each.value.group]]
  }

  dynamic "load_balancer" {
    for_each = contains(keys(local.frontends), each.key) ? [local.frontends[each.key]] : []
    content {
      target_group_arn = aws_lb_target_group.frontend[load_balancer.value].arn
      container_name   = each.key
      container_port   = each.value.port
    }
  }

  dynamic "service_registries" {
    for_each = contains(keys(local.discovery_services), each.key) ? [local.discovery_services[each.key]] : []
    content {
      registry_arn = aws_service_discovery_service.internal[service_registries.value].arn
    }
  }

  depends_on = [aws_lb_listener_rule.control, aws_lb_listener_rule.portal]
}

output "endpoints" {
  value = {
    alb_dns_name       = aws_lb.public.dns_name
    postgres           = module.data.postgres
    cluster_arn        = aws_ecs_cluster.main.arn
    migration_task_arn = aws_ecs_task_definition.service["migration"].arn
    runner_task_arn    = aws_ecs_task_definition.runner.arn
  }
}

resource "aws_ecs_task_definition" "runner" {
  family                   = "${var.name}-runner"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = var.role_arns["execution"]
  task_role_arn            = var.role_arns["runner-bootstrap"]
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.config.cpu_architecture
  }
  container_definitions = jsonencode([{
    name                   = "runner"
    image                  = lookup(local.images, "runner", null)
    essential              = true
    readonlyRootFilesystem = true
    stopTimeout            = 15
    environment = [
      { name = "AGENTOPS_GATEWAY_ORIGIN", value = "https://${local.hosts.gateway}:8443" },
      { name = "AGENTOPS_WORKLOAD_CA_PEM", value = var.config.workload_ca_pem },
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group = local.logs["runner"], awslogs-region = var.region, awslogs-stream-prefix = "turn"
      }
    }
  }])
  lifecycle {
    precondition {
      condition = (
        contains(keys(var.config.image_digests), "runner") &&
        length(lookup(var.config.secret_arns, "runner", {})) == 0 &&
        startswith(var.config.workload_ca_pem, "-----BEGIN CERTIFICATE-----")
      )
      error_message = "The runner requires a pinned image and public trust anchor and has no secret references."
    }
  }
  depends_on = [aws_cloudwatch_log_group.workloads]
}

output "guardrails" {
  value = {
    private_services    = alltrue([for service in aws_ecs_service.private : !one(service.network_configuration).assign_public_ip])
    public_tls          = aws_lb_listener.https.protocol == "HTTPS"
    has_runner_service  = contains(keys(aws_ecs_service.private), "runner")
    runner_secret_count = length(lookup(var.config.secret_arns, "runner", {}))
    production          = var.production
  }
}
