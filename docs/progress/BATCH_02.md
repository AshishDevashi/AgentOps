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
