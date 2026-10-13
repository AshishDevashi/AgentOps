# AgentOps final-year project report draft

## Abstract

AgentOps integrates declarative AI agents with deterministic authorization,
durable approval and audit for cloud operations. The implementation uses a
versioned manifest, an isolated reasoning turn, a tool gateway and a
transactional PostgreSQL journal. The project evaluated authorization and
failure recovery on reproducible synthetic tasks. Local results support
scoped enforcement in the tested scenarios. Cloud behavior remains an
external validation requirement.

## Introduction and problem

An AI-generated proposal may be incorrect, manipulated by task data, or
issued in the wrong environment. Directly passing a proposal to an
infrastructure SDK gives the model authority it should never hold. A
cloud operator also needs a record of the approved invocation, what
dispatched, and whether an external side effect can be confirmed.

The objectives were to enforce team and resource scope, separate reasoning
from side effects, bind independent review to an immutable invocation,
recover workflows after interruptions, and produce testable evidence.

## Background and related work

NIST describes risk management across the AI lifecycle. The OWASP GenAI
project identifies prompt injection, excessive agency and unsafe output
handling as relevant risks. AgentOps uses those concerns to motivate
technical controls on external effects and a reproducible security
evaluation. It does not assert that the model is trustworthy.
[NIST AI RMF](https://www.nist.gov/itl/ai-risk-management-framework) ·
[OWASP GenAI risks](https://genai.owasp.org/llm-top-10/)

Temporal supplies workflow and activity history, timers and signals.
PostgreSQL row policies and role grants complement scoped application
authorization. OPA provides policy decisions through a separately
validated interface. The implementation combines these systems within
a single organization with multiple teams.
[Temporal workflows](https://docs.temporal.io/workflows) ·
[PostgreSQL row security](https://www.postgresql.org/docs/17/ddl-rowsecurity.html) ·
[OPA documentation](https://www.openpolicyagent.org/docs/)

## Requirements and research questions

FR-01 through FR-14 cover OIDC, scoping, agent publication, execution,
tool schemas, OPA, independent approvals, temporary credentials, provider
adapters, budgets, audit and trace correlation, UI, deployment and
reference agents. The nonfunctional targets include 50 concurrent
synthetic executions, Control API p95 below 300 ms, policy p95 below
50 ms, 80% core coverage, and initial RPO and RTO objectives.
[Specification](../SRS.md)

The evaluation asked whether forbidden operations stay outside the
adapter, whether a valid approval survives worker restart, and what
application and policy latency the controlled local workload observes.
There is no insecure live AWS comparison or claim of universal resistance
to prompt injection.

## System and technology selection

React and TypeScript provide the browser portal. A FastAPI BFF implements
OIDC PKCE and server-side session resolution. SQLAlchemy and Alembic
manage database access and schema transitions. Temporal owns orchestration
progress, while PostgreSQL owns authoritative business state. OPA evaluates
reviewed deterministic rules. The runner is a fixed application process
locally and has a separately configured one-off Fargate task definition
for staging. OpenTelemetry routes operational signals to local Prometheus,
Tempo and Loki for Grafana. Docker Compose makes the local experiment
repeatable. Terraform prepares the AWS reference deployments.
[Architecture diagrams](ARCHITECTURE_DIAGRAMS.md) · [ADRs](../adr/DECISIONS.md)

## Database and API design

Published agent and policy versions are immutable. Composite foreign keys
and transaction-scoped row policies reinforce team ownership. An execution
references its immutable version, policy epoch and permission profile.
Approval rows bind the canonical digest and expiration. Dispatch checks
the current state and commits the lease and audit separately from the
provider call. The database outbox delivers bounded commands with
deduplication. The API publishes a checked OpenAPI contract, with
idempotency keys for public mutations and SSE replay cursors.
[Database design](../DATABASE_SCHEMA.md) · [API documentation](../API_CONTRACTS.md)

## Runtime, identity and approvals

The runner submits one typed model result within a bounded turn. The
gateway accepts only installed tool versions and configured scopes,
treats tool output as untrusted, and denies when policy cannot be verified.
Local identity uses Keycloak for browser acceptance. ECS bootstrap tests
check signed audience, task identity, region, challenge expiry and replay
using a stubbed STS exchange and real PostgreSQL. Production rollout
requires live task identity and routing validation.

Independent reviewers approve a specific digest before its expiry.
Cancellation or a stale epoch invalidates a pending or approved action
before the transactional claim. If an external write outcome is
uncertain, the invocation remains UNKNOWN and only a human can reconcile
it. The journal cannot make a database transaction atomic with AWS.

## Cloud infrastructure and observability

Terraform keeps separate state and settings for staging and the production
reference. Workloads and RDS use private subnets. ACM serves ingress TLS.
Runner and execution roles differ from the gateway role, and protected
GitHub jobs have separate plan and deployment privileges. The audit
archive uses a dedicated RSA signing key, separate storage encryption and
version retention. The local stack verifies correlated audit, trace and
metrics with synthetic tool outcomes. No cloud resources were deployed
in the reported evaluation.

## Testing methodology and results

Test inputs use synthetic data. PostgreSQL, Keycloak, OPA, Temporal and
Chromium run locally. SDK wire contracts stub AWS responses and
infrastructure plans use a Terraform mock provider. Negative cases cover
identity, cross-team routes, policy outages, approval racing, replay,
uncertain dispatch and schema-invalid output. The recovery exercise uses
a disposable source and target and verifies preservation of the execution,
outbox and signed audit chain. The benchmark records actual concurrency,
latency, error rates, environment, and observed limitations.
[Test evidence](../progress/TEST_EVIDENCE.md) ·
[Performance report](../BENCHMARK.md)

The final Python suite passed 113 tests (71 unit and 42 integration) and
measured 83.02% core line coverage. The final browser tests exercised registry publication, team scoping,
execution review and approval expiry. The reference scenario verified all
five agents and captured both reviewer and operator sessions. During the
ten-minute benchmark, the API served 26.98 requests per second. Control
API p95 was 63.55 ms and OPA evaluation p95 was 10.22 ms. The system had
50 executions in flight and 42 simultaneously RUNNING, which missed the
strict 50-running target. The final synthetic restore took 0.250 seconds
after target readiness and preserved the committed records checked by the
test. See the [verification record](../progress/TEST_EVIDENCE.md#ao-028-final-local-commands).

## Security evaluation and limitations

Security conclusions are limited to the assessed controls. Tenant scope
and immutable approvals passed the local negative journeys. The runner
has no direct infrastructure grants and workload identities remain
unverified in AWS. Local backup timing does not establish cloud RPO or
RTO. Dependency and image findings are tracked separately, and the
release image gate remains in force. There is no validated production
SLO, independent external review, or hosted CI run.
[Security assessment](../security/FINAL_ASSESSMENT.md) ·
[Release evidence](../progress/FINAL_RELEASE_STATUS.md)

## Future work and conclusion

Clear release-image findings, run hosted checks, and obtain sandbox
authorization for effective IAM, network, provider, audit delivery and
teardown tests. Validate Temporal HA, telemetry retention, operational
load and cloud recovery before production. The demonstrated system
provides a reproducible foundation for enforcing and observing scoped
agent actions.

## AI-assisted development disclosure

Codex supported implementation, code review, test authoring, iteration,
runbook drafting and this report. The repository records the code and
test outputs. Earlier owner acceptance is recorded for AO-001 and AO-002.
Human review of the later implementation and examination under the
institution's academic integrity rules remain required. This draft
presents generated contributions as AI-assisted work and reports measured
results only. Candidate authors should add their own analysis and verify
their institution's disclosure requirements.
