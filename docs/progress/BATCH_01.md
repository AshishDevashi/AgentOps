# Batch 01 core platform

Authorized scope is AO-003 through AO-012. The project owner accepted AO-001 and
AO-002 based on the reported local evidence. Starting commit is `26347b6` on
the local branch `batch-01/core-platform`.

Implement in backlog order and validate each ticket before creating its local
commit. Preserve ADR-001 through ADR-019. Use local Compose and synthetic data.

## Review scope

The batch adds PostgreSQL migrations, isolated runtime roles, transaction-local
RLS, Keycloak-backed browser sessions, immutable registry and policy versions,
scoped catalog reads, an audit hash chain and leased outbox, execution and event
APIs, a private capability-bound gateway, model adapters, and a Temporal worker.
The worker uses only the fixed synthetic runner. Database and provider wires
carry the configured schemas. Workflow history carries identifiers, bounds, and
status codes.

The architecture's explicit `execution:<uuid>` workflow identifier resolves
the runtime specification's shorthand. The development Compose overlay
publishes PostgreSQL, OPA, and Temporal on loopback only. Tool proposals fail
closed at the AO-012 boundary. Live provider calls, the AWS bootstrap broker,
and hosted CI remain outside local verification.

## Follow-on readiness

| Tickets | Readiness |
|---|---|
| AO-013 | Core policy, audit, and runtime predecessors are available for review. Implement independent authorization and the invocation journal next. |
| AO-014–AO-016 | Follow the gateway, approval, dispatch, and adapter dependency order. |
| AO-017 | Runtime is available. Wait for dispatch and reconciliation before telemetry completion. |
| AO-018 | Registry and execution API predecessors are available for portal work after authorization. |
| AO-019–AO-021 | Depend on approvals, portal, adapters, and reference scenarios as listed in the backlog. |
| AO-022 | Foundation predecessor is accepted. Infrastructure changes require separate authorization. |

See the [local runtime instructions](../runbooks/OPERATIONS.md#run-the-local-core-platform).

## Ticket checkpoints

- AO-003 implemented and verified with real PostgreSQL.

- AO-004 implemented and locally verified. implement Keycloak BFF sessions and RBAC.

- AO-005 implemented and locally verified. publish strict immutable agent versions.

- AO-006 implemented and locally verified. install versioned tool catalog and fake adapters.

- AO-007 implemented and locally verified. evaluate versioned policies through OPA.

- AO-008 implemented and locally verified. persist audit chain and lease outbox delivery.

- AO-009 implemented and locally verified. add bounded execution API and scoped SSE.

- AO-010 implemented and locally verified. scope runner capabilities and launch the fixed local process.

- AO-011 implemented and locally verified. reserve token budgets and validate three provider adapters.

- AO-012 implemented and locally verified with worker process kill, bounded tool denial, and cancellation.
