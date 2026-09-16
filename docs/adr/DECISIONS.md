# Architecture decision records
Status accepted by user: ADR-001 OpenAI-compatible + Bedrock (provider independence; adapter complexity); ADR-002 ECS Fargate (task isolation and managed infrastructure; AWS dependence); ADR-003 custom controlled runtime (security control; maintain loop); ADR-004 single org/multiple teams (simpler isolation; no SaaS); ADR-005 Compose + AWS staging (repeatable offline development; local isolation differs); ADR-006 YAML + portal (reviewable declarative config; no uploaded code); ADR-007 Apache-2.0 (permissive, patent terms; preserve notices).

The project owner accepted the existing defaults for ADR-008 through ADR-019 on 2026-12-01 during the AO-001 review.

| ADR | Accepted decision | Rationale and trade-off |
|---|---|---|
| [ADR-008](ADR-008.md) | Temporal workflow orchestration | Durable approvals and replay, with operational overhead compared with a custom queue. |
| [ADR-009](ADR-009.md) | Open Policy Agent | Independent deterministic evaluation and a policy bundle lifecycle. |
| [ADR-010](ADR-010.md) | PostgreSQL and transactional outbox | Atomic approvals and audit, with business state coupled to PostgreSQL. |
| ADR-011 | Gateway-only AWS credentials | Enforces the tool boundary and concentrates privileged access in the gateway. |
| ADR-012 | Fixed, controlled tool adapters | Reduces the attack surface and limits extensibility. |
| ADR-013 | Isolated task per model turn, subject to performance validation | Releases compute during approvals and incurs task startup overhead. |
| ADR-014 | No blind retries of ambiguous external writes | Avoids duplicate writes and requires reconciliation of unknown outcomes. |
| ADR-015 | OIDC Backend for Frontend | Protects browser tokens and requires session and CSRF controls. |
| ADR-016 | Immutable versions and live policy epoch | Preserves reproducibility and revocation. Stale executions stop. |
| [ADR-017](ADR-017.md) | Local fake providers | Supports credential-free local checks. Real staging tests remain mandatory. |
| ADR-018 | React/FastAPI monorepo | Keeps component boundaries and shared contracts in one repository. |
| ADR-019 | Signed audit checkpoints | Supports tamper detection and requires signing key and retention management. |

Record individual ADR files during implementation with context, options, decision, consequences, status/date/owner and links. Do not change accepted decisions without explicit user approval.
