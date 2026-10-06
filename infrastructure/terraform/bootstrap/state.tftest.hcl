mock_provider "aws" {}

variables {
  account_id  = "123456789012"
  bucket_name = "agentops-synthetic-state"
}

run "encrypted_versioned_state" {
  command = plan

  assert {
    condition = (
      aws_s3_bucket_ownership_controls.state.rule[0].object_ownership == "BucketOwnerEnforced" &&
      aws_s3_bucket_versioning.state.versioning_configuration[0].status == "Enabled" &&
      aws_s3_bucket_public_access_block.state.block_public_acls &&
      aws_s3_bucket_public_access_block.state.block_public_policy &&
      aws_s3_bucket_public_access_block.state.ignore_public_acls &&
      aws_s3_bucket_public_access_block.state.restrict_public_buckets &&
      aws_kms_key.state.enable_key_rotation &&
      one(aws_s3_bucket_server_side_encryption_configuration.state.rule).bucket_key_enabled &&
      one(one(aws_s3_bucket_server_side_encryption_configuration.state.rule).apply_server_side_encryption_by_default).sse_algorithm == "aws:kms"
    )
    error_message = "State must be versioned, KMS encrypted, bucket-owner controlled, and private."
  }

  assert {
    condition = (
      local.state_bucket_denials[0].Condition.Bool["aws:SecureTransport"] == "false" &&
      local.state_bucket_denials[1].Condition.StringNotEquals["s3:x-amz-server-side-encryption"] == "aws:kms" &&
      contains(keys(local.state_bucket_denials[2].Condition.StringNotEquals), "s3:x-amz-server-side-encryption-aws-kms-key-id")
    )
    error_message = "The state bucket must reject plaintext transport and objects without the designated KMS key."
  }

  assert {
    condition = (
      !contains(local.staging_state_policy[1].Action, "s3:DeleteObject") &&
      contains(local.staging_state_policy[2].Action, "s3:DeleteObject") &&
      endswith(local.staging_state_policy[2].Resource, "/staging/terraform.tfstate.tflock")
    )
    error_message = "Only the exact lock object may be deleted by the state operator."
  }
}
