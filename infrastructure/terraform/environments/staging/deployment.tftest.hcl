mock_provider "aws" {}

run "separate_federated_roles" {
  command = plan
  module {
    source = "../../modules/deployment"
  }
  variables {
    account_id = "123456789012"
    region     = "eu-west-2"
    name       = "agentops-staging"
    config = {
      repository_subject      = "synthetic@1/agentops@2"
      state_bucket            = "agentops-synthetic-state"
      state_kms_key           = "arn:aws:kms:eu-west-2:123456789012:key/11111111-2222-3333-4444-555555555555"
      migration_task_arn      = "arn:aws:ecs:eu-west-2:123456789012:task-definition/agentops-staging-migration:7"
      migration_execution_arn = "arn:aws:iam::123456789012:role/agentops-staging-pull-migration"
    }
  }

  assert {
    condition = (
      jsondecode(aws_iam_role.github["plan"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:synthetic@1/agentops@2:environment:staging-plan" &&
      jsondecode(aws_iam_role.github["deploy"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == "repo:synthetic@1/agentops@2:environment:staging-deploy" &&
      jsondecode(aws_iam_role_policy.deploy.policy).Statement[5].Resource == var.config.migration_execution_arn &&
      !strcontains(aws_iam_role_policy.plan.policy, "PutObject") &&
      !strcontains(aws_iam_role_policy.plan.policy, "GetSecretValue")
    )
    error_message = "The plan role must stay read-only and deployment may pass only the dedicated migration execution role."
  }
}
