resource "aws_security_group" "ingress" {
  name        = "${var.name}-ingress"
  description = "Reviewed operator CIDRs to HTTPS entry"
  vpc_id      = var.network.vpc_id
}

resource "aws_security_group" "postgres" {
  name        = "${var.name}-postgres"
  description = "TLS PostgreSQL from trusted application subnets and roles"
  vpc_id      = var.network.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "public_tls" {
  for_each          = var.config.ingress_cidrs
  security_group_id = aws_security_group.ingress.id
  description       = "HTTPS from reviewed operator network"
  cidr_ipv4         = each.value
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

locals {
  task_groups = var.network.task_security_group_ids
  links = {
    browser_portal  = [aws_security_group.ingress.id, local.task_groups["portal"], 8443]
    browser_control = [aws_security_group.ingress.id, local.task_groups["service"], 8443]
    worker_gateway  = [local.task_groups["launcher"], local.task_groups["gateway"], 8443]
    worker_temporal = [local.task_groups["launcher"], local.task_groups["temporal"], 7233]
    control_db      = [local.task_groups["service"], aws_security_group.postgres.id, 5432]
    gateway_db      = [local.task_groups["gateway"], aws_security_group.postgres.id, 5432]
    worker_db       = [local.task_groups["launcher"], aws_security_group.postgres.id, 5432]
    temporal_db     = [local.task_groups["temporal"], aws_security_group.postgres.id, 5432]
    migration_db    = [local.task_groups["migration"], aws_security_group.postgres.id, 5432]
    archive_db      = [local.task_groups["audit"], aws_security_group.postgres.id, 5432]
    control_otel    = [local.task_groups["service"], local.task_groups["telemetry"], 4318]
    gateway_otel    = [local.task_groups["gateway"], local.task_groups["telemetry"], 4318]
    worker_otel     = [local.task_groups["launcher"], local.task_groups["telemetry"], 4318]
  }
}

resource "aws_vpc_security_group_ingress_rule" "service" {
  for_each                     = local.links
  description                  = replace(each.key, "_", " ")
  security_group_id            = each.value[1]
  referenced_security_group_id = each.value[0]
  ip_protocol                  = "tcp"
  from_port                    = each.value[2]
  to_port                      = each.value[2]
}

resource "aws_vpc_security_group_egress_rule" "service" {
  for_each                     = local.links
  description                  = replace(each.key, "_", " ")
  security_group_id            = each.value[0]
  referenced_security_group_id = each.value[1]
  ip_protocol                  = "tcp"
  from_port                    = each.value[2]
  to_port                      = each.value[2]
}

resource "aws_vpc_security_group_egress_rule" "proxy" {
  for_each = var.config.private_egress_group_id == null ? toset([]) : toset(["service", "gateway"])

  description                  = "TLS to reviewed private egress proxy"
  security_group_id            = local.task_groups[each.key]
  referenced_security_group_id = var.config.private_egress_group_id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

resource "aws_service_discovery_private_dns_namespace" "internal" {
  name = var.config.workload_tls_server_name
  vpc  = var.network.vpc_id
}

resource "aws_service_discovery_service" "internal" {
  for_each = toset(["gateway", "temporal", "telemetry"])
  name     = each.key
  dns_config {
    namespace_id = aws_service_discovery_private_dns_namespace.internal.id
    dns_records {
      ttl  = 10
      type = "A"
    }
  }
}
