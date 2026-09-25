# Batch 01 core platform

Authorized scope is AO-003 through AO-012. The project owner accepted AO-001 and
AO-002 based on the reported local evidence. Starting commit is `26347b6` on
the local branch `batch-01/core-platform`.

Implement in backlog order and validate each ticket before creating its local
commit. Preserve ADR-001 through ADR-019. Use local Compose and synthetic data.

- AO-003 implemented and verified with real PostgreSQL.

- AO-004 implemented and locally verified. implement Keycloak BFF sessions and RBAC.

- AO-005 implemented and locally verified. publish strict immutable agent versions.

- AO-006 implemented and locally verified. install versioned tool catalog and fake adapters.

- AO-007 implemented and locally verified. evaluate versioned policies through OPA.

- AO-008 implemented and locally verified. persist audit chain and lease outbox delivery.

- AO-009 implemented and locally verified. add bounded execution API and scoped SSE.

- AO-010 implemented and locally verified. scope runner capabilities and launch the fixed local process.

- AO-011 implemented and locally verified. reserve token budgets and validate three provider adapters.
