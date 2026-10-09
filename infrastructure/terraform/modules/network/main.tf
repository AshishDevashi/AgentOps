variable "name" {
  type = string
}

variable "account_id" {
  type = string
}

variable "region" {
  type = string
}

variable "vpc_cidr" {
  type = string
}

variable "availability_zones" {
  type = list(string)
}

variable "archive_bucket" {
  type    = string
  default = null
}

locals {
  zones = { for index, zone in var.availability_zones : zone => index }
  interfaces = merge({
    ecr_api = { service = "ecr.api", group = "artifact" }
    ecr_dkr = { service = "ecr.dkr", group = "artifact" }
    logs    = { service = "logs", group = "artifact" }
    ecs     = { service = "ecs", group = "control" }
    sts     = { service = "sts", group = "identity" }
    secrets = { service = "secretsmanager", group = "secrets" }
  }, var.archive_bucket == null ? {} : { kms = { service = "kms", group = "audit" } })
}

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = var.name }
}

resource "aws_default_security_group" "closed" {
  vpc_id  = aws_vpc.main.id
  ingress = []
  egress  = []
}

resource "aws_subnet" "public" {
  for_each                = local.zones
  vpc_id                  = aws_vpc.main.id
  availability_zone       = each.key
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, each.value)
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.name}-public-${each.key}" }
}

resource "aws_subnet" "private" {
  for_each                = local.zones
  vpc_id                  = aws_vpc.main.id
  availability_zone       = each.key
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, each.value + 2)
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.name}-private-${each.key}" }
}

resource "aws_internet_gateway" "public" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${var.name}-public" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${var.name}-public" }
}

resource "aws_route" "internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.public.id
}

resource "aws_route_table_association" "public" {
  for_each       = aws_subnet.public
  route_table_id = aws_route_table.public.id
  subnet_id      = each.value.id
}

resource "aws_route_table" "private" {
  for_each = local.zones
  vpc_id   = aws_vpc.main.id
  tags     = { Name = "${var.name}-private-${each.key}" }
}

resource "aws_route_table_association" "private" {
  for_each       = aws_subnet.private
  route_table_id = aws_route_table.private[each.key].id
  subnet_id      = each.value.id
}

resource "aws_security_group" "task" {
  for_each    = toset(["service", "launcher", "gateway", "runner", "migration", "portal", "temporal", "telemetry", "audit"])
  name        = "${var.name}-${each.key}"
  description = "AgentOps ${each.key} task"
  vpc_id      = aws_vpc.main.id
}

resource "aws_security_group" "endpoint" {
  for_each    = toset(["artifact", "control", "identity", "secrets", "audit"])
  name        = "${var.name}-endpoint-${each.key}"
  description = "AgentOps ${each.key} VPC endpoints"
  vpc_id      = aws_vpc.main.id
}

locals {
  endpoint_clients = merge({
    for group in ["migration", "portal", "temporal", "telemetry", "audit"] :
    "${group}_artifact" => [group, "artifact"]
    }, {
    for group in ["migration", "portal", "temporal", "telemetry", "audit"] :
    "${group}_secrets" => [group, "secrets"]
    }, {
    service_artifact  = ["service", "artifact"]
    launcher_artifact = ["launcher", "artifact"]
    gateway_artifact  = ["gateway", "artifact"]
    runner_artifact   = ["runner", "artifact"]
    launcher_control  = ["launcher", "control"]
    gateway_identity  = ["gateway", "identity"]
    service_secrets   = ["service", "secrets"]
    launcher_secrets  = ["launcher", "secrets"]
    gateway_secrets   = ["gateway", "secrets"]
  }, var.archive_bucket == null ? {} : { archive_kms = ["audit", "audit"] })
}

resource "aws_vpc_security_group_ingress_rule" "endpoint" {
  for_each                     = local.endpoint_clients
  description                  = "HTTPS from ${each.value[0]} tasks"
  security_group_id            = aws_security_group.endpoint[each.value[1]].id
  referenced_security_group_id = aws_security_group.task[each.value[0]].id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

resource "aws_vpc_security_group_egress_rule" "endpoint" {
  for_each                     = local.endpoint_clients
  description                  = "HTTPS to ${each.value[1]} endpoints"
  security_group_id            = aws_security_group.task[each.value[0]].id
  referenced_security_group_id = aws_security_group.endpoint[each.value[1]].id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

resource "aws_vpc_security_group_egress_rule" "runner_gateway" {
  description                  = "Private TLS to the tool gateway"
  security_group_id            = aws_security_group.task["runner"].id
  referenced_security_group_id = aws_security_group.task["gateway"].id
  ip_protocol                  = "tcp"
  from_port                    = 8443
  to_port                      = 8443
}

resource "aws_vpc_security_group_ingress_rule" "runner_gateway" {
  description                  = "Private TLS from the runner"
  security_group_id            = aws_security_group.task["gateway"].id
  referenced_security_group_id = aws_security_group.task["runner"].id
  ip_protocol                  = "tcp"
  from_port                    = 8443
  to_port                      = 8443
}

resource "aws_vpc_endpoint" "interface" {
  for_each            = local.interfaces
  vpc_id              = aws_vpc.main.id
  service_name        = "com.amazonaws.${var.region}.${each.value.service}"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = [for subnet in aws_subnet.private : subnet.id]
  private_dns_enabled = true
  security_group_ids  = [aws_security_group.endpoint[each.value.group].id]
  tags                = { Name = "${var.name}-${each.key}" }
}

resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.main.id
  service_name      = "com.amazonaws.${var.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [for table in aws_route_table.private : table.id]

  # Fargate fetches ECR image layers from the regional service bucket.
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([{
      Effect    = "Allow"
      Principal = "*"
      Action    = "s3:GetObject"
      Resource  = "arn:aws:s3:::prod-${var.region}-starport-layer-bucket/*"
      }], [for statement in [
      {
        Effect    = "Allow", Principal = "*", Action = ["s3:GetObject", "s3:PutObject"],
        Resource  = "arn:aws:s3:::${coalesce(var.archive_bucket, "disabled-archive")}/checkpoints/*",
        Condition = { StringEquals = { "aws:PrincipalArn" = "arn:aws:iam::${var.account_id}:role/${var.name}-audit-exporter" } }
      },
      {
        Effect    = "Allow", Principal = "*", Action = "s3:ListBucket", Resource = "arn:aws:s3:::${coalesce(var.archive_bucket, "disabled-archive")}",
        Condition = { StringEquals = { "aws:PrincipalArn" = "arn:aws:iam::${var.account_id}:role/${var.name}-audit-exporter", "s3:prefix" = "checkpoints/" } }
      }
    ] : statement if var.archive_bucket != null])
  })
  tags = { Name = "${var.name}-image-layers" }
}

resource "aws_vpc_security_group_egress_rule" "image_layers" {
  for_each          = aws_security_group.task
  description       = "HTTPS to the S3 ECR image-layer endpoint"
  security_group_id = each.value.id
  prefix_list_id    = aws_vpc_endpoint.s3.prefix_list_id
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

output "placement" {
  value = {
    vpc_id                  = aws_vpc.main.id
    public_subnets          = { for zone, subnet in aws_subnet.public : zone => subnet.id }
    private_subnets         = { for zone, subnet in aws_subnet.private : zone => subnet.id }
    private_route_tables    = { for zone, table in aws_route_table.private : zone => table.id }
    task_security_group_ids = { for role, group in aws_security_group.task : role => group.id }
  }
}
