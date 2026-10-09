mock_provider "aws" {}

run "isolated_archive_and_scheduler" {
  command = plan
  module {
    source = "../../modules/audit"
  }
  variables {
    name       = "agentops-staging"
    region     = "eu-west-2"
    account_id = "123456789012"
    config = {
      archive_bucket = "agentops-synthetic-archive"
      state_bucket   = "agentops-synthetic-state"
      state_prefix   = "staging/terraform.tfstate"
      alert_email    = "operator@example.invalid"
      retention_days = 90
    }
    exporter = {
      image           = "123456789012.dkr.ecr.eu-west-2.amazonaws.com/agentops-staging/migration@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      database_secret = "arn:aws:secretsmanager:eu-west-2:123456789012:secret:archive-login-abcdef"
      public_key_pem  = "-----BEGIN PUBLIC KEY-----"
      private_subnets = ["subnet-01234567", "subnet-01234568"]
      security_group  = "sg-01234567"
      cluster_arn     = "arn:aws:ecs:eu-west-2:123456789012:cluster/agentops-staging"
      cpu_arch        = "ARM64"
      start_schedule  = false
    }
  }

  assert {
    condition = (
      aws_s3_bucket.archive.object_lock_enabled &&
      aws_cloudtrail.audit.enable_log_file_validation &&
      aws_cloudtrail.audit.is_multi_region_trail &&
      aws_kms_key.signing.key_usage == "SIGN_VERIFY" &&
      aws_scheduler_schedule.archive["archive"].state == "DISABLED" &&
      !one(one(aws_scheduler_schedule.archive["archive"].target).ecs_parameters).network_configuration[0].assign_public_ip
    )
    error_message = "Archive retention, signed records, validated CloudTrail and private disabled-by-default scheduling are required."
  }
}
