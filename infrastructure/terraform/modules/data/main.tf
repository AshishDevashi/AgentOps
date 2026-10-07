variable "name" {
  type = string
}

variable "subnet_ids" {
  type = list(string)
}

variable "security_group_id" {
  type = string
}

variable "production" {
  type = bool
}

variable "engine_version" {
  type = string
}

variable "final_snapshot" {
  type = bool
}

resource "aws_kms_key" "database" {
  description             = "${var.name} PostgreSQL and managed master secret"
  deletion_window_in_days = 30
  enable_key_rotation     = true
}

resource "aws_db_subnet_group" "private" {
  name       = var.name
  subnet_ids = var.subnet_ids
}

resource "aws_db_parameter_group" "tls" {
  name   = "${var.name}-postgres17"
  family = "postgres17"
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
}

resource "aws_db_instance" "postgres" {
  identifier                      = var.name
  engine                          = "postgres"
  engine_version                  = var.engine_version
  instance_class                  = var.production ? "db.m7g.large" : "db.t4g.medium"
  allocated_storage               = var.production ? 50 : 20
  max_allocated_storage           = var.production ? 200 : 50
  storage_type                    = "gp3"
  storage_encrypted               = true
  kms_key_id                      = aws_kms_key.database.arn
  db_name                         = "agentops"
  username                        = "agentops_bootstrap"
  manage_master_user_password     = true
  master_user_secret_kms_key_id   = aws_kms_key.database.arn
  multi_az                        = var.production
  db_subnet_group_name            = aws_db_subnet_group.private.name
  vpc_security_group_ids          = [var.security_group_id]
  parameter_group_name            = aws_db_parameter_group.tls.name
  publicly_accessible             = false
  auto_minor_version_upgrade      = true
  backup_retention_period         = var.production ? 35 : 7
  copy_tags_to_snapshot           = true
  deletion_protection             = var.production
  delete_automated_backups        = !var.production
  skip_final_snapshot             = !var.production && !var.final_snapshot
  final_snapshot_identifier       = var.production || var.final_snapshot ? "${var.name}-final" : null
  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]
  apply_immediately               = false
  performance_insights_enabled    = true
  performance_insights_kms_key_id = aws_kms_key.database.arn
}

output "postgres" {
  value = {
    endpoint          = aws_db_instance.postgres.address
    master_secret_arn = one(aws_db_instance.postgres.master_user_secret).secret_arn
  }
}
