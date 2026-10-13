# Implementation backlog

Execute in dependency order. Each ticket requires tests, actual command results, documentation and human review. Dependencies refer to AO identifiers. No cloud apply without approval.

## AO-001 — Foundation
- Dependencies: —
- Scope: Scaffold monorepo, lock versions, Makefile, CI lint, official license, env example.
- Acceptance: Clean clone bootstrap and lint; no secrets; human reviews ADR defaults.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Accepted locally by the project owner. ADR defaults approved. Hosted CI and PR validation pending because the local repository has no GitHub remote. See [AO-001 review](adr/AO-001_REVIEW.md).

## AO-002 — Compose baseline
- Dependencies: 001
- Scope: Compose PostgreSQL, Temporal, Keycloak, OPA; health checks, fake mode.
- Acceptance: make up ready; no AWS keys; restart preserves DB.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Accepted locally by the project owner. Hosted CI and PR validation pending. See [AO-002 review](adr/AO-002_REVIEW.md).

## AO-003 — Schema and migrations
- Dependencies: 002
- Scope: Implement relational schema, roles, RLS, constraints and migration tests.
- Acceptance: Clean upgrade; cross-team FK/RLS rejection; audit role cannot update.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-003).

## AO-004 — OIDC and RBAC
- Dependencies: 003
- Scope: BFF session, CSRF, memberships, seeded teams.
- Acceptance: Invalid token, CSRF, inactive membership and cross-team tests.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-004).

## AO-005 — Agent registry
- Dependencies: 004
- Scope: Strict manifest schema, immutable versions, profile grants, publish API.
- Acceptance: Reject arbitrary URL/code/ARN, duplicate YAML keys; immutable version.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-005).

## AO-006 — Tool registry and fake adapters
- Dependencies: 005
- Scope: Fixed tool schemas, risk classifications and typed fake outputs.
- Acceptance: Unknown tool/extra args rejected; schema contract tests.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-006).

## AO-007 — Policy bundles
- Dependencies: 006
- Scope: DSL validation, Rego, activate epoch, preview.
- Acceptance: OPA outage/stale/deny override/high-risk tests.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-007).

## AO-008 — Audit and outbox
- Dependencies: 003
- Scope: Append procedure, sequence/hash, dispatch audit, leases and delivery.
- Acceptance: Rollback atomic; duplicate event harmless; chain tamper detected.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-008).

## AO-009 — Execution API
- Dependencies: 005,008
- Scope: Start/list/cancel, budgets, idempotency, events.
- Acceptance: Duplicate key same result; mismatch 409; SSE scope.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-009).

## AO-010 — Runner identity and launcher
- Dependencies: 009
- Scope: Scoped runtime sessions, fake launcher, AWS bootstrap design proof.
- Acceptance: Expired/replayed token fails; runner cannot dispatch; no Docker socket.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-010).

## AO-011 — Model providers
- Dependencies: 010
- Scope: Fake, OpenAI-compatible, Bedrock adapter and proxy reservation.
- Acceptance: Schema parity; bounded token/time; no endpoint override.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-011).

## AO-012 — Temporal runtime
- Dependencies: 009,011
- Scope: Workflow, activities, turn loop, signals/timers, crash recovery.
- Acceptance: Replay after worker kill; bounded tool calls; cancel.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-012).

## AO-013 — Gateway authorization
- Dependencies: 007,008,012
- Scope: Load state, validate inputs, deny by default, invocation journal.
- Acceptance: Forbidden operation never reaches fake adapter.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-013).

## AO-014 — Human approvals
- Dependencies: 013
- Scope: Independent decisions, TTL, digest, transactional consumption.
- Acceptance: Concurrent approval/reject, replay, expiry, mutation blocked.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-014).

## AO-015 — Dispatch and reconciliation
- Dependencies: 014
- Scope: Claim, execute fake adapter, classify unknown, no blind retry.
- Acceptance: Crash injection before/after call; no duplicate writes.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-015).

## AO-016 — AWS tool adapters
- Dependencies: 015
- Scope: Boto3 fixed methods, STS session, scoped resource validation.
- Acceptance: Stubber tests; IAM staging tests deferred to 026.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified with SDK stubs. Live IAM checks are deferred to AO-026. See [batch evidence](progress/TEST_EVIDENCE.md#ao-016).

## AO-017 — Telemetry
- Dependencies: 012,015
- Scope: OTel spans, metrics, logs, collector, dashboard/alerts.
- Acceptance: Trace links, no secrets, bounded label cardinality.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-017).

## AO-018 — Portal shell and registry
- Dependencies: 005,009
- Scope: Login, overview, agents and tools; generated client.
- Acceptance: Playwright publish and scoped list.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-018).

## AO-019 — Portal execution and approval
- Dependencies: 014,018
- Scope: Timeline SSE, cancel, approval detail, policy preview, audit.
- Acceptance: Independent user flow, stale state, reconnect.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-019).

## AO-020 — Reference agents
- Dependencies: 016,019
- Scope: Five manifests and deterministic fixtures.
- Acceptance: All five run offline; forbidden and approval demos.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See [batch evidence](progress/TEST_EVIDENCE.md#ao-020).

## AO-021 — Security regression
- Dependencies: 015,019,020
- Scope: Threat matrix, race and cross-team tests.
- Acceptance: All mandatory negative scenarios pass.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified. See the [security regression matrix](security/REGRESSION_MATRIX.md) and [batch evidence](progress/TEST_EVIDENCE.md#ao-021).

## AO-022 — Terraform bootstrap/network
- Dependencies: 001
- Scope: Remote state, VPC, endpoints, ECR, budget and IAM modules.
- Acceptance: fmt/validate/plan; human review no apply.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified using credential-free plans. Human review and a live AWS plan are pending. See the [Terraform foundation](../infrastructure/terraform/README.md) and [batch evidence](progress/TEST_EVIDENCE.md#ao-022).

## AO-023 — Terraform compute/data
- Dependencies: 022,010
- Scope: ECS services/tasks, RDS, ALB, secrets, Temporal, OTel.
- Acceptance: Plan least privilege, private routing, approved task roles.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified with mock plans, isolated runner proof checks, and image builds. Live ECS identity, private transit, and staging start remain AO-026 gates.

## AO-024 — Deployment pipeline
- Dependencies: 023
- Scope: GitHub OIDC, digest build, migrations, staging approval, rollback.
- Acceptance: No static credentials; plan and deploy roles distinct.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Pipeline implemented and validated locally. Hosted execution and image publication remain blocked by the security gate and external authorization.

## AO-025 — Audit archive/operations
- Dependencies: 017,023
- Scope: Encrypted archive, checkpoint, CloudTrail, alarms, restore runbook.
- Acceptance: Tamper detection and isolated restore evidence.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Implemented and locally verified, including signed checkpoint tamper detection and an independent PostgreSQL restore. Cloud archive delivery remains NOT RUN.

## AO-026 — Real AWS staging validation
- Dependencies: 016,024,025
- Scope: Human-approved deploy, provider smoke, IAM negatives, approved sandbox reboot.
- Acceptance: CloudTrail correlation; runner denied direct AWS; teardown record.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: BLOCKED. Credential-free preparation and the authorization runbook are available. Live AWS, provider, IAM, CloudTrail, and teardown acceptance are NOT RUN.

## AO-027 — Load/recovery tests
- Dependencies: 021,026
- Scope: k6 synthetic load, worker and DB recovery, restore benchmark.
- Acceptance: Publish raw results, compare SRS targets; disclose failures.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Local benchmark and recovery completed. Control and policy latency passed. Peak RUNNING concurrency was 42 and the strict 50-running target failed. AWS-specific load and recovery remain blocked by AO-026.

## AO-028 — Release and academic evidence
- Dependencies: 027
- Scope: README, diagrams, runbooks, demo, report, SBOM and release notes.
- Acceptance: Clean install, security review, DoD checklist, human release approval.
- Deliverables: code/config in the relevant repository module, automated tests or reproducible verification commands, updated contracts/docs and PR evidence.
- Status: Local release candidate and academic evidence prepared. Clean installation, browser demo and coverage passed. Final release remains blocked by security findings, the strict concurrency target and external verification. See [release status](progress/FINAL_RELEASE_STATUS.md).
