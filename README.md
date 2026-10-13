# AgentOps

AgentOps is a self-hosted platform for teams that want AI-assisted cloud
investigation and remediation with enforceable boundaries. Agents are
versioned YAML manifests. Operators run them through a browser portal,
reviewers decide sensitive actions independently, and auditors can trace
a decision back to its execution.

The local release candidate demonstrates the stack with synthetic data.
The AWS staging configuration is available for review of private ECS
workloads, RDS, and scoped IAM. See the [release gates](docs/progress/FINAL_RELEASE_STATUS.md).

## Architecture

```mermaid
flowchart LR
  User[Browser] --> Portal[React portal and FastAPI BFF]
  Portal --> IdP[OIDC]
  Portal --> PG[(PostgreSQL and transactional outbox)]
  PG --> Worker[Temporal worker]
  Worker <--> Temporal[Temporal]
  Worker --> Runner[Fixed runner for one active turn]
  Runner --> Gateway[Private tool gateway and model proxy]
  Worker --> Gateway
  Gateway --> PG
  Gateway --> OPA[Open Policy Agent]
  Gateway --> Models[Fake, OpenAI-compatible or Bedrock]
  Gateway --> Tools[Fixed adapters and STS]
  Portal & Worker & Gateway --> Trace[OTel Collector]
  Trace --> Grafana[Prometheus, Tempo, Loki and Grafana]
```

The BFF owns identity and team checks. PostgreSQL stores business state,
policies, approvals and redacted audit history. Temporal resumes executions
after durable approval waits. The runner uses a one-turn capability and
has no infrastructure permissions. The gateway validates tool schemas
and the current OPA policy, consumes valid approvals transactionally,
and records uncertain provider outcomes for reconciliation. Cloud
operations are routed through preconfigured roles and resource scopes.

The stack uses Python, FastAPI, SQLAlchemy, Alembic, React, TypeScript,
PostgreSQL, Temporal, Keycloak for local OIDC, OPA, Docker Compose,
Terraform, ECS Fargate, and OpenTelemetry. [Architecture and decisions](docs/SYSTEM_ARCHITECTURE.md)

## Quick start

Install Git, Make, Docker with Compose, OpenSSL, and the versions of
Python, Node, uv, and pnpm pinned in the repository. The first run needs
access to public package and image registries. Start Docker and run:

```sh
make bootstrap
pnpm --filter @agentops/web-portal exec playwright install chromium
make demo
```

The demo starts isolated loopback services and runs a real browser.
It publishes and executes five synthetic agents, then verifies a forbidden
request, independent approval, rejected remediation, audit, trace and
metrics. Capture screenshots and browser video with `AGENTOPS_CAPTURE_DEMO=1 make demo`.
The command removes its own disposable service data.

To use the portal and Grafana interactively:

```sh
export AGENTOPS_GRAFANA_PASSWORD="$(openssl rand -hex 16)"
make demo-serve
```

Open the printed HTTPS loopback portal URL. Sign in as
`local-operator` with `local-operator-demo`. Open a private browser session
for `local-approver` with `local-approver-demo` and select **Platform**.
Use the printed Grafana URL and sign in as `local-observer` with the
password set above. This disposable stack uses a locally generated
certificate. Stop it with **Ctrl-C**.

In the portal choose **Agents → New agent**, validate and publish one of
the versioned YAML manifests under `agents/`, and select its version
under **Executions → New execution**. The demo guide includes exact tasks
and the independent approval journey. [Demo walkthrough](docs/academic/DEMO_GUIDE.md)

## Persistent local infrastructure

```sh
make up
make status
make logs
make down
```

`make down` preserves the checkout's PostgreSQL volume. A confirmed
`make reset-demo CONFIRM_LOCAL_RESET=1` intentionally removes it. The
[local operations runbook](docs/runbooks/OPERATIONS.md) shows persistent
application configuration, database roles, and loopback ports.

## Verification

```sh
make bootstrap lint typecheck test
make integration db-test security-regression e2e
make security recovery-test resilience-test coverage docs-check
make container-build container-smoke container-scan
make infra-check infra-security-modules
make benchmark
```

Install actionlint 1.7.12, Gitleaks 8.30.1, Terraform 1.14.8, Trivy 0.77.0, jq
and k6 2.1.0 for the respective targets. The infrastructure suite uses
mocked AWS providers and skips backend initialization. The benchmark uses
disposable fake providers and writes raw output under `.local/`.
The image scan produces vulnerability reports and CycloneDX SBOMs.
[Verification record](docs/progress/TEST_EVIDENCE.md)

## Repository and contracts

| Path | Contents |
|---|---|
| `apps/` | FastAPI Control API, React portal |
| `services/` | Temporal worker, fixed runner, gateway |
| `packages/` | Domain contracts, model adapters and telemetry |
| `database/` | Roles, migrations and transaction helpers |
| `contracts/` | OpenAPI, manifest schema, and fixed tool catalog |
| `agents/`, `policies/` | Synthetic agent manifests and reviewed Rego |
| `infrastructure/`, `observability/` | Images, Terraform and Compose telemetry |
| `docs/`, `tests/` | Runbooks, test evidence, academic report and verification |

## AWS and limits

The local candidate leaves cloud workflow authorization disabled. An
approved sandbox plan requires an AWS account, region and provider
approval, private networking and identity verification, and a passing
release image gate. The lower-cost staging and production-reference
roots use separate state and settings. Cloud availability, throughput,
IAM and recovery remain unverified. Container dependency findings
and nearby operational limits are recorded with the release evidence.
[AWS authorization guide](docs/runbooks/AWS_STAGING.md) · [Security assessment](docs/security/FINAL_ASSESSMENT.md)

AgentOps is licensed under [Apache 2.0](LICENSE).
