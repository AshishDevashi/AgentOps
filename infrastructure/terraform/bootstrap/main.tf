provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]
  default_tags {
    tags = {
      Project     = "AgentOps"
      Environment = "terraform-state"
      ManagedBy   = "Terraform"
    }
  }
}

resource "aws_kms_key" "state" {
  description             = "AgentOps remote Terraform state"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket" "state" {
  bucket = var.bucket_name
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_ownership_controls" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.state.arn
    }
    bucket_key_enabled = true
  }
}

locals {
  state_bucket_arn = "arn:aws:s3:::${var.bucket_name}"
  state_object_arn = "${local.state_bucket_arn}/staging/terraform.tfstate"
  state_bucket_denials = [
    {
      Sid       = "RequireTLS"
      Effect    = "Deny"
      Action    = "s3:*"
      Principal = "*"
      Resource  = [local.state_bucket_arn, "${local.state_bucket_arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    },
    {
      Sid       = "RequireKMS"
      Effect    = "Deny"
      Action    = "s3:PutObject"
      Principal = "*"
      Resource  = "${local.state_bucket_arn}/*"
      Condition = { StringNotEquals = { "s3:x-amz-server-side-encryption" = "aws:kms" } }
    },
    {
      Sid       = "RequireStateKey"
      Effect    = "Deny"
      Action    = "s3:PutObject"
      Principal = "*"
      Resource  = "${local.state_bucket_arn}/*"
      Condition = { StringNotEquals = { "s3:x-amz-server-side-encryption-aws-kms-key-id" = aws_kms_key.state.arn } }
    }
  ]
}

resource "aws_s3_bucket_policy" "state" {
  bucket = aws_s3_bucket.state.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = local.state_bucket_denials
  })
  depends_on = [aws_s3_bucket_public_access_block.state]
}

output "state_bucket" {
  value = var.bucket_name
}

output "state_kms_key_arn" {
  value = aws_kms_key.state.arn
}

output "state_region" {
  value = var.region
}

locals {
  staging_state_policy = [
    {
      Effect    = "Allow"
      Action    = "s3:ListBucket"
      Resource  = local.state_bucket_arn
      Condition = { StringEquals = { "s3:prefix" = "staging/terraform.tfstate" } }
    },
    {
      Effect   = "Allow"
      Action   = ["s3:GetObject", "s3:PutObject"]
      Resource = local.state_object_arn
    },
    {
      Effect   = "Allow"
      Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
      Resource = "${local.state_object_arn}.tflock"
    },
    {
      Effect   = "Allow"
      Action   = ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey"]
      Resource = aws_kms_key.state.arn
      Condition = {
        StringEquals = {
          "kms:ViaService"                   = "s3.${var.region}.amazonaws.com"
          "kms:EncryptionContext:aws:s3:arn" = local.state_bucket_arn
        }
      }
    }
  ]
}

# Attach this policy only to reviewed principals that may manage staging state.
output "staging_backend_access_policy" {
  value = jsonencode({
    Version   = "2012-10-17"
    Statement = local.staging_state_policy
  })
}
