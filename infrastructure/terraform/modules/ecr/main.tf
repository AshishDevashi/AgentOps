variable "name" {
  type = string
}

locals {
  images = toset([
    "control-api", "web-portal", "workflow-worker", "tool-gateway", "runner",
    "migration", "opa", "temporal", "collector", "prometheus", "tempo", "loki", "grafana", "alertmanager",
  ])
}

resource "aws_kms_key" "images" {
  description             = "${var.name} ECR repositories"
  enable_key_rotation     = true
  deletion_window_in_days = 30
}

resource "aws_ecr_repository" "application" {
  for_each             = local.images
  name                 = "${var.name}/${each.key}"
  image_tag_mutability = "IMMUTABLE"

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = aws_kms_key.images.arn
  }

  image_scanning_configuration {
    scan_on_push = true
  }
}

output "repository_arns" {
  value = [for repo in aws_ecr_repository.application : repo.arn]
}

output "repository_urls" {
  value = { for name, repo in aws_ecr_repository.application : name => repo.repository_url }
}
