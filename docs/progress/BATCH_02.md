# Batch 02 security and application

Authorized scope is AO-013 through AO-022. The local batch branch starts at
`4a86dc3`. The owner accepted AO-001 and AO-002. The Batch 01 evidence and
a fresh 26-test integration run verify the local predecessors through AO-012.
Preserve ADR-001 through ADR-019. Use disposable local fixtures and no cloud
credentials.

## Ticket checkpoints

- AO-013 implemented and locally verified. The gateway authenticates worker
  proofs, resolves encrypted committed proposals, checks scope and OPA, and
  journals immutable decisions atomically with audit and timeline events.
- AO-014 implemented and locally verified. The gateway binds each approval
  to one digest. The Control API enforces independent decisions and durable
  replay. Temporal resumes after a decision even if the worker restarted.
- AO-015 implemented and locally verified. Dispatch consumes approvals in
  the leased claim transaction. Expired and ambiguous outcomes require
  human reconciliation. Provider calls are never repeated for such records.
- AO-016 implemented and locally verified with AWS SDK stubs. The fixed
  adapters use short-lived, resource-scoped sessions. Real IAM and AWS
  validation remain an AO-026 gate.
- AO-017 implemented and locally verified. The worker links execution
  traces, application metrics use bounded labels, and Grafana provisions
  seven dashboards over Prometheus, Tempo, and Loki.
- AO-018 implemented and locally verified. The portal uses the HTTPS
  BFF origin, scoped registry views, a server-validated manifest preview,
  and the generated OpenAPI client. Chromium exercised real Keycloak.
- AO-019 implemented and locally verified. The portal connects execution
  management, resumable SSE, independent approval, audit, policy preview,
  team settings, and model usage to the scoped APIs.
- AO-020 implemented and locally verified. All five manifests publish
  and execute with scoped synthetic adapters. The demo verified the
  forbidden resource, rejected remediation, audit record, trace, and metric.
- AO-021 implemented and locally verified. Dispatch locks the live independent
  approver before consuming approval. Policy activation audits each
  invalidation and wakes the affected workflow. The regression covers team
  boundaries, races, malformed tool responses, and transaction rollback.
- AO-022 implemented and locally verified. The separate state bootstrap
  prepares KMS-encrypted, versioned state. Staging configures native S3
  locking, two-zone private routing, service endpoints, immutable ECR,
  budget alerts, and scoped task roles. Mock plans and the pinned Trivy
  gate passed. Human infrastructure review remains pending.

## Local commits

| Ticket | Commit |
|---|---|
| AO-013 | `4dc90c7` |
| AO-014 | `55a79e6` |
| AO-015 | `c24f25a` |
| AO-016 | `6d609b6` |
| AO-017 | `6449806` |
| AO-018 | `a7f964e` |
| AO-019 | `f63faff`, with browser fixture correction `43204b1` |
| AO-020 | `bd4e12c` |
| AO-021 | `71e815b` |
| AO-022 | `feat(AO-022): add credential-free Terraform foundation` |

The aggregate branch is `batch-02/security-and-application`.
No Terraform state backend was initialized, no resources were provisioned,
and no commits were pushed.

## Remaining gates

- AO-023 can proceed after human review and approval of the Batch 02
  handoff. AO-010 and AO-022 have local evidence. Exercise private placement,
  internal TLS, per-service roles and credentials, and approved egress.
- AO-024 waits for AO-023. Define GitHub OIDC trust, separate plan and deploy
  authorities, digest deployment, and migration and rollback gates.
- AO-025 waits for AO-023. AO-017 supplies telemetry. Review archive,
  CloudTrail state access auditing, alarm delivery and restore evidence.
- AO-026 waits for AO-024 and AO-025. AO-016 has SDK-stub evidence.
  Require explicit sandbox authorization and verify real identities, trust,
  network reachability, direct runner denial, and CloudTrail correlation.
- AO-027 waits for AO-026. AO-021 supplies security regression evidence.
  Run load, resilience, and recovery benchmarks.
- AO-028 waits for AO-027. Complete clean install, hosted validation,
  security review, evidence, and human release approval.
