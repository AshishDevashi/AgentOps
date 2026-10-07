mock_provider "aws" {}

run "staging_defaults" {
  command = plan
  variables {
    account_id         = "123456789012"
    availability_zones = ["eu-west-2a", "eu-west-2b"]
    budget_amount_usd  = 100
    budget_email       = "operator@example.invalid"
  }

  assert {
    condition = (
      length(output.network.public_subnets) == 2 &&
      length(output.network.private_subnets) == 2 &&
      length(output.container_repositories) == 14 &&
      contains(keys(output.task_role_arns), "runner-bootstrap")
    )
    error_message = "Two-zone placement, the required image repositories, and a separate bootstrap role are required."
  }
}

run "reject_wildcard_role_and_task" {
  command = plan
  variables {
    account_id                 = "123456789012"
    availability_zones         = ["eu-west-2a", "eu-west-2b"]
    budget_amount_usd          = 100
    budget_email               = "operator@example.invalid"
    gateway_target_roles       = ["arn:aws:iam::123456789012:role/agentops-sandbox/*"]
    runner_task_definition_arn = "arn:aws:ecs:eu-west-2:123456789012:task-definition/agentops-staging-runner"
  }
  expect_failures = [var.gateway_target_roles, var.runner_task_definition_arn]
}

run "deny_unsafe_placement_and_budget" {
  command = plan
  variables {
    account_id         = "123456789012"
    availability_zones = ["eu-west-2a", "eu-west-2a"]
    budget_amount_usd  = 0
    budget_email       = "operator@example.invalid"
  }
  expect_failures = [var.availability_zones, var.budget_amount_usd]
}

run "runner_network_isolation" {
  command = plan
  module {
    source = "../../modules/network"
  }
  variables {
    name               = "agentops-staging"
    account_id         = "123456789012"
    region             = "eu-west-2"
    vpc_cidr           = "10.42.0.0/16"
    availability_zones = ["eu-west-2a", "eu-west-2b"]
  }

  assert {
    condition = (
      alltrue([for subnet in aws_subnet.private : !subnet.map_public_ip_on_launch]) &&
      length(aws_route_table_association.private) == 2 &&
      length(aws_default_security_group.closed.ingress) == 0 &&
      length(aws_default_security_group.closed.egress) == 0 &&
      toset([for link in values(local.endpoint_clients) : link[1] if link[0] == "runner"]) == toset(["artifact"]) &&
      aws_vpc_security_group_egress_rule.runner_gateway.to_port == 8443 &&
      alltrue([for endpoint in aws_vpc_endpoint.interface : endpoint.private_dns_enabled]) &&
      aws_flow_log.main.traffic_type == "ALL"
    )
    error_message = "The runner must have isolated placement, fixed TLS paths, and flow logging."
  }

  assert {
    condition = (
      jsondecode(aws_vpc_endpoint.s3.policy).Statement[0].Action == "s3:GetObject" &&
      jsondecode(aws_vpc_endpoint.s3.policy).Statement[0].Resource == "arn:aws:s3:::prod-eu-west-2-starport-layer-bucket/*"
    )
    error_message = "The S3 endpoint serves only the selected regional ECR image layers."
  }
}

run "iam_disabled_by_default" {
  command = plan
  module {
    source = "../../modules/iam"
  }
  variables {
    name                       = "agentops-staging"
    account_id                 = "123456789012"
    region                     = "eu-west-2"
    repository_arns            = ["arn:aws:ecr:eu-west-2:123456789012:repository/agentops-staging/runner"]
    gateway_target_roles       = []
    runner_task_definition_arn = null
  }

  assert {
    condition     = length(aws_iam_role_policy.gateway) == 0 && length(aws_iam_role_policy.launcher) == 0
    error_message = "The launcher and gateway must have no operational permissions by default."
  }
}

run "iam_pins_gateway_and_launcher" {
  command = plan
  module {
    source = "../../modules/iam"
  }
  variables {
    name                       = "agentops-staging"
    account_id                 = "123456789012"
    region                     = "eu-west-2"
    repository_arns            = ["arn:aws:ecr:eu-west-2:123456789012:repository/agentops-staging/runner"]
    gateway_target_roles       = ["arn:aws:iam::123456789012:role/agentops-sandbox/read-only"]
    runner_task_definition_arn = "arn:aws:ecs:eu-west-2:123456789012:task-definition/agentops-staging-runner:7"
  }

  assert {
    condition = (
      jsondecode(aws_iam_role_policy.gateway[0].policy).Statement[0].Resource[0] == one(var.gateway_target_roles) &&
      toset(jsondecode(aws_iam_role_policy.gateway[0].policy).Statement[0].Action) == toset(["sts:AssumeRole", "sts:TagSession", "sts:SetSourceIdentity"]) &&
      local.runner_launch_statement.Resource == var.runner_task_definition_arn &&
      local.runner_launch_statement.Condition.ArnEquals["ecs:cluster"] == "arn:aws:ecs:eu-west-2:123456789012:cluster/agentops-staging"
    )
    error_message = "The gateway and launcher must pin the reviewed roles, runner revision, and cluster."
  }
}

run "immutable_encrypted_images" {
  command = plan
  module {
    source = "../../modules/ecr"
  }
  variables {
    name = "agentops-staging"
  }

  assert {
    condition = alltrue([for image in aws_ecr_repository.application :
      image.image_tag_mutability == "IMMUTABLE" &&
      one(image.encryption_configuration).encryption_type == "KMS" &&
      one(image.image_scanning_configuration).scan_on_push
    ])
    error_message = "Application repositories must encrypt, scan, and pin tags."
  }
}

run "monthly_budget_alerts" {
  command = plan
  module {
    source = "../../modules/budget"
  }
  variables {
    name        = "agentops-staging"
    amount_usd  = 100
    alert_email = "operator@example.invalid"
  }

  assert {
    condition = (
      aws_budgets_budget.sandbox.time_unit == "MONTHLY" &&
      aws_budgets_budget.sandbox.limit_unit == "USD" &&
      toset([for alert in aws_budgets_budget.sandbox.notification : alert.notification_type]) == toset(["ACTUAL", "FORECASTED"])
    )
    error_message = "The monthly USD sandbox budget must alert on actual and forecasted costs."
  }
}
