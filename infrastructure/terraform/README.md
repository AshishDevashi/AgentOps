# Terraform foundation

AO-022 defines two independently reviewed roots. `bootstrap` owns the
versioned, private S3 state bucket and its rotating KMS key. State and lock
writes require TLS and the designated key. The staging root owns the VPC,
endpoints, image repositories, budget, and task roles. Resources are tagged for
the AgentOps project and their environment. No application database migration
is associated with this ticket.

## Verify locally

Put Terraform 1.14.8 and Trivy 0.77.0 on PATH. The AWS provider is locked at
6.74.0 with signed registry checksums for Darwin ARM64 and Linux AMD64 and
ARM64. The first provider install contacts the HashiCorp distribution
service. The static gate runs Trivy with synthetic inputs and the checks
embedded in the pinned release. High and critical findings fail the build.

```sh
make infra-check
```

The individual targets are `make infra-fmt`, `make infra-validate`,
`make infra-plan`, and `make infra-security`. Validation and plan tests use
fresh copies, disable backend initialization, and clear AWS configuration
and credential inputs. Every plan test uses a mocked AWS provider and
synthetic inputs. These plans verify configuration and policy shape. Live
identity, endpoint reachability, and effective AWS permissions require a
separately authorized staging review. [Terraform provider mocks](https://developer.hashicorp.com/terraform/language/tests/mocking)

## State and networking

- After human review, a dedicated bootstrap operator provides the sandbox
  account ID, AWS region, and globally unique bucket name. Preserve the
  bootstrap state in approved encrypted operator storage. The staging S3
  backend uses the default Terraform workspace, `staging/terraform.tfstate`,
  and native `.tflock` locking. Its separate backend configuration needs
  `bucket`, `region`, `kms_key_id` set to the full bootstrap key ARN, and
  `allowed_account_ids` set to the reviewed account. Keep backend inputs and
  state private. The bootstrap output policy limits object access to the
  designated state and lock. Each CI principal's state permissions are
  reviewed separately in AO-024. [Terraform S3 backend](https://developer.hashicorp.com/terraform/language/backend/s3)
- The staging network uses two selected availability zones. Public subnets
  reserve placement for a later HTTPS ALB. Private subnets have no internet
  default route. The runner security group permits private TLS to the
  gateway and the ECR and CloudWatch Logs endpoints needed by Fargate.
  The private S3 endpoint permits reads from the regional ECR layer bucket.
  Only the gateway can reach the STS endpoint. The runner signs its bootstrap
  request and the gateway relays it. The launcher alone can reach the ECS
  endpoint. [ECR endpoint requirements](https://docs.aws.amazon.com/AmazonECR/latest/userguide/vpc-endpoints.html)
- VPC flow logs record accepted and rejected traffic in a KMS-encrypted log
  group with 30-day retention. A dedicated flow-log role trusts the regional
  service source and sandbox account. The log-group discovery action uses the
  resource wildcard required by CloudWatch Logs. [Flow log role](https://docs.aws.amazon.com/vpc/latest/userguide/flow-logs-iam-role.html)
- Five private ECR repositories encrypt images with KMS and enforce immutable
  tags and scan-on-push. The monthly sandbox budget alerts its designated
  recipient above 80% actual and 100% forecasted. Budget alerts do not cap spend.

## Task identities and review gates

The runner bootstrap and control task roles have no identity permissions.
The ECS execution role is separate and can pull the five AgentOps repositories
and publish to their corresponding log streams. Registry token retrieval uses
the resource wildcard required by ECR. The launcher has no launch grant
until an exact runner task definition revision is configured. Its grant
requires the staging cluster and limits PassRole to the runner bootstrap
and execution roles. The gateway has no STS grant until explicit same-account
roles under `/agentops-sandbox/` are selected. The target trust and target
resource policies need review with the adapter in AO-026.

AO-023 owns workload placement and TLS, secrets, database and telemetry
configuration, and scoped egress for the model proxy. Gateway AWS adapters
will also need approved connectivity for their exact APIs and sandbox bucket
aliases before live validation. The current S3 endpoint is deliberately
limited to ECR layers. Confirm service endpoint availability and quotas in
the chosen AZs. The static scan identifies one low-severity finding for
S3 access logging on the state bucket. State access auditing and retention
belong to the AO-025 CloudTrail and archive review. Runtime attachment of
policies and live IAM, logging, cost, and routing checks remain staging gates.
