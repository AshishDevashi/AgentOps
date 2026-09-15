# System architecture
## Context and deployment
```mermaid
flowchart LR
 U[Operator browser] --> P[Portal / Control API]
 P --> DB[(PostgreSQL)]
 P --> T[Temporal]
 T --> W[Workflow worker]
 W --> R[Isolated runner task]
 R --> G[Internal tool gateway]
 R --> M[Model provider proxy]
 G --> O[OPA]
 G --> DB
 G --> STS[AWS STS / fixed tools]
 P & W & R & G --> C[OTel collector]
 C --> B[Metrics / logs / traces]
```
Monorepo with five application deployables: portal, control API, worker, runner, gateway (model proxy is a separately authorized gateway route, not a sixth deployable). PostgreSQL is business-state authority; Temporal owns orchestration progression. Use transaction outbox for commands/events crossing DB and Temporal. Workflow ID `execution:<uuid>`; stable IDs and reconciliation prevent duplicate starts. No direct runner database or Temporal access. Runner is a trusted fixed image, not user code; one task per active model turn on AWS, stopped while awaiting approval. Worker launches task and polls/stops with bounded activity; runner calls scoped internal endpoints to read input and submit validated turn result. Local launcher uses a fixed trusted runner service with per-turn subprocess or container and no Docker socket in application containers; local isolation not equivalent to Fargate.

## Responsibilities and trust
Control API owns human auth, registry, publication, approval and read APIs. Worker owns lifecycle and reconciles outbox; gateway owns policy decisions, dispatch journal, credentials and model adapter calls. Runner owns pure bounded reasoning loop step: submit context to proxy, return typed model decision, never execute tool directly. Model proxy reserves budget before provider call. Worker submits proposed tool to gateway; gateway independently validates execution and identity. PostgreSQL roles separate writes by component; migration role separate. OPA sidecar/internal only; no public endpoints except ALB/API. All privileged tool credentials remain in gateway. Browser never accesses internal services. Internal workload credentials must be verified (see identity spec).

## Repository layout
`apps/{web-portal,control-api}`, `services/{workflow-worker,agent-runner,tool-gateway}`, `packages/{domain-models,security,telemetry,model-providers,agentops-sdk}`, `agents/`, `tools/aws/`, `policies/{rego,tests}`, `database/migrations/`, `contracts/`, `infrastructure/terraform/{modules,environments}`, `observability/`, `tests/{integration,e2e,security,performance}`, `docs/`, `.github/workflows/`. Python package names use underscores, directory names may use hyphens. Shared domain library cannot import services. No circular dependencies.

## Failure semantics
DB unavailable: reject new privileged work; OPA unavailable: deny; provider timeout: bounded retry only when no side effect risk, account for uncertain cost; worker restart: replay; runner lost: retry bounded turn; tool dispatch uncertain: UNKNOWN, reconcile or operator intervention. No automatic compensation of external writes. Cancellation prevents new dispatch, cannot undo committed actions. State versions and transactional locks linearize competing decisions. Deployment uses compatible workflow changes and expand/contract migrations.
