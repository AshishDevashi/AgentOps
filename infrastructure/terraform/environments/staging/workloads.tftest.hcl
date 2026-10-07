mock_provider "aws" {}

run "configured_workloads" {
  command = plan
  variables {
    account_id         = "123456789012"
    availability_zones = ["eu-west-2a", "eu-west-2b"]
    budget_amount_usd  = 100
    budget_email       = "operator@example.invalid"
    workloads = {
      domain                  = "portal.example.invalid"
      acm_certificate_arn     = "arn:aws:acm:eu-west-2:123456789012:certificate/b542084a-5fdf-4ca1-842b-abbc59f599c0"
      ingress_cidrs           = ["192.0.2.0/24"]
      oidc_issuer             = "https://sso.example.invalid"
      oidc_client_id          = "synthetic-app"
      postgres_engine_version = "17.12"
      final_snapshot          = false
      cpu_architecture        = "ARM64"
      desired_count           = 1
      enable_ecs_bootstrap    = true
      workload_ca_pem         = "-----BEGIN CERTIFICATE-----"
      image_digests = {
        for image in ["control-api", "web-portal", "workflow-worker", "tool-gateway", "runner", "migration", "opa", "temporal", "collector", "prometheus", "tempo", "loki", "grafana", "alertmanager"] :
        image => "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
      }
      secret_arns = {
        for service, names in {
          control-api     = ["AGENTOPS_TLS_CERT_PEM", "AGENTOPS_TLS_KEY_PEM", "AGENTOPS_CONTROL_DSN", "AGENTOPS_AUDIT_READER_DSN", "AGENTOPS_BFF_SIGNING_KEY", "AGENTOPS_OIDC_CLIENT_SECRET"]
          web-portal      = ["AGENTOPS_TLS_CERT_PEM", "AGENTOPS_TLS_KEY_PEM"]
          workflow-worker = ["AGENTOPS_WORKER_DSN", "AGENTOPS_WORKER_PROOF_KEY", "AGENTOPS_WORKLOAD_CA_PEM", "AGENTOPS_TEMPORAL_CLIENT_CERT_PEM", "AGENTOPS_TEMPORAL_CLIENT_KEY_PEM"]
          tool-gateway    = ["AGENTOPS_TLS_CERT_PEM", "AGENTOPS_TLS_KEY_PEM", "AGENTOPS_GATEWAY_DSN", "AGENTOPS_TOOL_ARGUMENT_KEY", "AGENTOPS_WORKER_PROOF_KEY", "AGENTOPS_AWS_TOOL_PROFILES_JSON", "AGENTOPS_WORKLOAD_CA_PEM"]
          temporal        = ["POSTGRES_PWD", "TEMPORAL_TLS_SERVER_CERT_DATA", "TEMPORAL_TLS_SERVER_KEY_DATA", "TEMPORAL_TLS_SERVER_CA_CERT_DATA", "TEMPORAL_TLS_FRONTEND_CERT_DATA", "TEMPORAL_TLS_FRONTEND_KEY_DATA", "TEMPORAL_TLS_CLIENT1_CA_CERT_DATA"]
          collector       = ["AGENTOPS_TLS_CERT_PEM", "AGENTOPS_TLS_KEY_PEM", "GF_SECURITY_ADMIN_PASSWORD"]
          migration       = ["AGENTOPS_MIGRATION_DSN"]
        } :
        service => { for name in names : name => "arn:aws:secretsmanager:eu-west-2:123456789012:secret:${service}/${name}-abcdef" }
      }
      temporal_namespace       = "agentops-contract-test"
      workload_tls_server_name = "test.agentops.internal"
    }
  }

  assert {
    condition     = output.workload_guardrails == { private_services = true, public_tls = true, has_runner_service = false, runner_secret_count = 0, production = false }
    error_message = "HTTPS-only ingress, private service ENIs and a one-off secret-free runner are mandatory."
  }
}
