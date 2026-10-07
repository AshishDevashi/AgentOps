# Compute and data

The staging and production-reference roots default to the foundation only.
With reviewed workload inputs, the plan adds Fargate, an ACM HTTPS ALB, and
RDS PostgreSQL. The state keys are distinct. RDS owns its administrator
secret. Terraform consumes references to pre-provisioned Secrets Manager
records and keeps secret values out of HCL and state. Set `desired_count`
to zero for the first stage while operators provision SQL roles, apply
migrations, and initialize Temporal. Service activation requires the
explicit ECS bootstrap switch and separate deployment authorization.

| Control | Staging | Production reference |
|---|---|---|
| Database | Single AZ, 7-day backup retention, opt-in final snapshot | Multi-AZ, 35-day backups, deletion protection, final snapshot |
| Services | One replica per active service | Two control and portal replicas, single Temporal and telemetry task; production gateway disabled |
| Network | Same two-zone private task placement, constrained HTTPS ingress and group-based egress | Same boundaries in a separate account and VPC |
| Logs | 30-day encrypted workload logs | 90-day encrypted workload logs |
| Cost | Smaller database and service footprint | More replicas, database standby, storage, snapshots, and regional infrastructure charges |

Control and portal targets share the same origin through ALB path routing
and use HTTPS to private targets. The ALB relies on task placement and
security groups for backend identity. The browser validates the ALB ACM
certificate. The worker and one-turn runner validate the gateway with the
configured private CA. OPA is an immutable loopback sidecar. Temporal uses
private mTLS and separate databases, and application RDS DSNs require
`sslmode=verify-full&sslrootcert=/etc/agentops/rds-ca.pem`. Retain or rotate
the pinned public trust bundle through a reviewed image build.

The optional proxy settings pair a fixed HTTPS origin and a reviewed
security group. OIDC and the OpenAI-compatible adapter can use that path.
Bedrock and the sandbox tools need operator-reviewed endpoints, exact IAM
permissions and service quotas. The runner has no AWS API route, no Docker
socket, no AWS grants and no injected secrets. The task metadata role
only signs a short-lived token-bound STS request. The gateway relays that
fixed request and consumes the database challenge once. Private ALB,
WAN proxy, service discovery and RDS/TLS wiring require live verification.
[Temporal TLS template](https://github.com/temporalio/temporal/blob/v1.32.2/docker/config_template.yaml)

Prerequisites include ACM, deployment PKI, approved OIDC issuer/client,
reviewed service secret references, and exact digest identifiers in the
environment ECR repositories. Register the pinned runner revision before
adding the launcher grant and activating service counts. Gateway role
mappings and model catalogs are deployment-owned. The approved Bedrock
model, endpoints and resource permissions need review before activation.
Gateway and launcher fail closed on missing configuration.

The private observability task runs built Collector, Prometheus, Tempo,
Loki, Alertmanager and Grafana images. Its staging stores use task-local
storage. A durable production telemetry topology, operator access review,
and Temporal HA are deployment gates. No live execution or failover was
verified by mock infrastructure plans.

`make container-build` builds the fourteen pinned release and support
images for the selected platform. `make container-smoke` checks non-root
application images, a disposable HTTPS portal, and an isolated runner
import. `make infra-check` validates configuration with stubbed AWS
responses and skips backend initialization.
