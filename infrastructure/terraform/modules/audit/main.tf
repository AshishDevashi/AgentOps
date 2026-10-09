variable "name" { type = string }
variable "account_id" { type = string }
variable "region" { type = string }

variable "config" {
  type = object({
    archive_bucket = string
    state_bucket   = string
    state_prefix   = string
    alert_email    = string
    retention_days = number
  })
  validation {
    condition = (
      var.config.archive_bucket != var.config.state_bucket &&
      alltrue([for bucket in [var.config.archive_bucket, var.config.state_bucket] : can(regex("^[a-z][a-z0-9-]{5,49}[a-z0-9]$", bucket))]) &&
      contains(["staging/terraform.tfstate", "production/terraform.tfstate"], var.config.state_prefix) &&
      can(regex("^[^@ ]+@[^@ ]+\\.[^@ ]+$", var.config.alert_email)) &&
      contains([90, 180, 365], var.config.retention_days)
    )
    error_message = "Choose distinct state and archive buckets, an exact state path, and reviewed retention and alert routing."
  }
}

locals {
  trail_arn   = "arn:aws:cloudtrail:${var.region}:${var.account_id}:trail/${var.name}"
  archive_arn = "arn:aws:s3:::${var.config.archive_bucket}"
  trail_path  = "${local.archive_arn}/cloudtrail/AWSLogs/${var.account_id}/*"
}

resource "aws_kms_key" "archive" {
  description             = "${var.name} CloudTrail and checkpoint storage"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  lifecycle {
    prevent_destroy = true
  }
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow", Principal = { AWS = "arn:aws:iam::${var.account_id}:root" },
        Action = "kms:*", Resource = "*"
      },
      {
        Effect = "Allow", Principal = { Service = "cloudtrail.amazonaws.com" },
        Action = "kms:GenerateDataKey*", Resource = "*",
        Condition = {
          StringEquals = {
            "aws:SourceArn"                            = local.trail_arn
            "kms:EncryptionContext:aws:cloudtrail:arn" = local.trail_arn
          }
        }
      },
      {
        Effect    = "Allow", Principal = { Service = "cloudtrail.amazonaws.com" },
        Action    = "kms:DescribeKey", Resource = "*",
        Condition = { StringEquals = { "aws:SourceArn" = local.trail_arn } }
      }
    ]
  })
}

resource "aws_kms_key" "signing" {
  description              = "${var.name} audit checkpoint signing"
  customer_master_key_spec = "RSA_3072"
  key_usage                = "SIGN_VERIFY"
  deletion_window_in_days  = 30
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket" "archive" {
  bucket              = var.config.archive_bucket
  object_lock_enabled = true
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_ownership_controls" "archive" {
  bucket = aws_s3_bucket.archive.id
  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_public_access_block" "archive" {
  bucket                  = aws_s3_bucket.archive.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "archive" {
  bucket = aws_s3_bucket.archive.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_object_lock_configuration" "archive" {
  bucket = aws_s3_bucket.archive.id
  rule {
    default_retention {
      mode = "GOVERNANCE"
      days = var.config.retention_days
    }
  }
  depends_on = [aws_s3_bucket_versioning.archive]
}

resource "aws_s3_bucket_server_side_encryption_configuration" "archive" {
  bucket = aws_s3_bucket.archive.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.archive.arn
    }
  }
}

resource "aws_s3_bucket_policy" "archive" {
  bucket = aws_s3_bucket.archive.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "TLSRequired", Effect = "Deny", Principal = "*", Action = "s3:*",
        Resource  = [local.archive_arn, "${local.archive_arn}/*"],
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
      {
        Effect    = "Allow", Principal = { Service = "cloudtrail.amazonaws.com" },
        Action    = "s3:GetBucketAcl", Resource = local.archive_arn,
        Condition = { StringEquals = { "aws:SourceArn" = local.trail_arn } }
      },
      {
        Effect    = "Allow", Principal = { Service = "cloudtrail.amazonaws.com" },
        Action    = "s3:PutObject", Resource = local.trail_path,
        Condition = { StringEquals = { "aws:SourceArn" = local.trail_arn, "s3:x-amz-acl" = "bucket-owner-full-control" } }
      }
    ]
  })
  depends_on = [aws_s3_bucket_public_access_block.archive]
}

resource "aws_cloudtrail" "audit" {
  name                          = var.name
  s3_bucket_name                = aws_s3_bucket.archive.id
  s3_key_prefix                 = "cloudtrail"
  include_global_service_events = true
  is_multi_region_trail         = true
  enable_logging                = true
  enable_log_file_validation    = true
  kms_key_id                    = aws_kms_key.archive.arn

  event_selector {
    read_write_type           = "All"
    include_management_events = true
    data_resource {
      type   = "AWS::S3::Object"
      values = ["arn:aws:s3:::${var.config.state_bucket}/${var.config.state_prefix}"]
    }
  }

  depends_on = [aws_s3_bucket_policy.archive, aws_s3_bucket_object_lock_configuration.archive]
}

resource "aws_iam_role" "exporter" {
  name = "${var.name}-audit-exporter"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Principal = { Service = "ecs-tasks.amazonaws.com" }, Action = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = var.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:ecs:${var.region}:${var.account_id}:*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "exporter" {
  name = "sign-and-append-checkpoints"
  role = aws_iam_role.exporter.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow", Action = "kms:Sign", Resource = aws_kms_key.signing.arn,
        Condition = { StringEquals = { "kms:SigningAlgorithm" = "RSASSA_PSS_SHA_256" } }
      },
      {
        Effect = "Allow", Action = ["kms:GenerateDataKey", "kms:Decrypt"], Resource = aws_kms_key.archive.arn,
        Condition = {
          StringEquals = { "kms:ViaService" = "s3.${var.region}.amazonaws.com" }
          StringLike   = { "kms:EncryptionContext:aws:s3:arn" = "${local.archive_arn}/checkpoints/*" }
        }
      },
      {
        Effect    = "Allow", Action = "s3:ListBucket", Resource = local.archive_arn,
        Condition = { StringEquals = { "s3:prefix" = "checkpoints/" } }
      },
      { Effect = "Allow", Action = ["s3:PutObject", "s3:GetObject"], Resource = "${local.archive_arn}/checkpoints/*" }
    ]
  })
}

locals {
  alarm_name = "${var.name}-ecs-task-count"
  alarm_arn  = "arn:aws:cloudwatch:${var.region}:${var.account_id}:alarm:${local.alarm_name}"
}

resource "aws_kms_key" "alarms" {
  description             = "${var.name} CloudWatch alarm notifications"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow", Principal = { AWS = "arn:aws:iam::${var.account_id}:root" },
        Action = "kms:*", Resource = "*"
      },
      {
        Effect    = "Allow", Principal = { Service = "cloudwatch.amazonaws.com" },
        Action    = ["kms:GenerateDataKey*", "kms:Decrypt"], Resource = "*",
        Condition = { StringEquals = { "aws:SourceArn" = local.alarm_arn, "aws:SourceAccount" = var.account_id } }
      }
    ]
  })
}

resource "aws_sns_topic" "alarms" {
  name              = "${var.name}-alerts"
  kms_master_key_id = aws_kms_key.alarms.arn
}

resource "aws_sns_topic_policy" "cloudwatch" {
  arn = aws_sns_topic.alarms.arn
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow", Principal = { Service = "cloudwatch.amazonaws.com" },
      Action    = "sns:Publish", Resource = aws_sns_topic.alarms.arn,
      Condition = { StringEquals = { "aws:SourceArn" = local.alarm_arn, "aws:SourceAccount" = var.account_id } }
    }]
  })
}

resource "aws_sns_topic_subscription" "operator" {
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.config.alert_email
}

resource "aws_cloudwatch_metric_alarm" "state_changes" {
  alarm_name          = local.alarm_name
  alarm_description   = "No active Control API replica in the private cluster"
  namespace           = "ECS/ContainerInsights"
  metric_name         = "RunningTaskCount"
  statistic           = "Minimum"
  dimensions          = { ClusterName = var.name, ServiceName = "control-api" }
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  period              = 60
  evaluation_periods  = 3
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

output "archive" {
  value = {
    bucket          = aws_s3_bucket.archive.id
    encryption_arn  = aws_kms_key.archive.arn
    signing_arn     = aws_kms_key.signing.arn
    export_role_arn = aws_iam_role.exporter.arn
  }
}

# ALB requires its own SSE-S3 log sink. Checkpoints and CloudTrail use the
# separate KMS-encrypted and retention-locked archive.
resource "aws_s3_bucket" "alb_logs" {
  bucket = "${var.config.archive_bucket}-alb"
}

resource "aws_s3_bucket_ownership_controls" "alb_logs" {
  bucket = aws_s3_bucket.alb_logs.id
  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_public_access_block" "alb_logs" {
  bucket                  = aws_s3_bucket.alb_logs.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "alb_logs" {
  bucket = aws_s3_bucket.alb_logs.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "alb_logs" {
  bucket = aws_s3_bucket.alb_logs.id
  rule {
    id     = "operator-retention"
    status = "Enabled"
    filter { prefix = "alb/" }
    expiration { days = var.config.retention_days }
  }
}

resource "aws_s3_bucket_policy" "alb_logs" {
  bucket = aws_s3_bucket.alb_logs.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow", Principal = { Service = "logdelivery.elasticloadbalancing.amazonaws.com" },
        Action    = "s3:PutObject", Resource = "${aws_s3_bucket.alb_logs.arn}/alb/AWSLogs/${var.account_id}/*",
        Condition = { ArnLike = { "aws:SourceArn" = "arn:aws:elasticloadbalancing:${var.region}:${var.account_id}:loadbalancer/app/${var.name}/*" } }
      },
      {
        Sid       = "RequireTLS", Effect = "Deny", Principal = "*", Action = "s3:*",
        Resource  = [aws_s3_bucket.alb_logs.arn, "${aws_s3_bucket.alb_logs.arn}/*"],
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      }
    ]
  })
  depends_on = [aws_s3_bucket_public_access_block.alb_logs]
}

output "load_balancer_log_bucket" {
  value      = aws_s3_bucket.alb_logs.id
  depends_on = [aws_s3_bucket_policy.alb_logs]
}
