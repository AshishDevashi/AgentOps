# PostgreSQL schema specification

Batch 02 proposal arguments use gateway-only authenticated encryption and
transaction-scoped row access. Approval rows enforce immutable invocation
bindings and expiry. The execution stores its current wait start and
accumulated approval wait seconds for active-budget accounting.
SQL migrations generated in AO-003, reviewed against this relational contract. UUID PK default generated server side; timestamptz created_at NOT NULL on all entities; updated_at/revision on mutable entities. JSONB validated at service boundary; FK deletes RESTRICT except short-lived tokens; no cascade deletion of audit/history. All scoped objects carry team_id; composite FK `(team_id,id)` prevents cross-team associations. Seed one organization. Unique names use normalized lowercase slugs.

| Table | Required fields beyond id, created_at | Constraints / indexes |
|---|---|---|
| organizations | slug, name | unique slug; singleton enforced |
| teams | organization_id, slug, name | unique org, slug |
| users | issuer, subject, display_name, active | unique issuer, subject |
| memberships | team_id, user_id, role, active | unique team,user,role |
| environments | slug, account_id, region, enabled | unique slug; sandbox flag |
| identity_profiles | team_id, environment_id, role_alias, tool_allowlist, enabled, revision | unique team,environment,alias |
| agents | team_id, slug, name, enabled, current_version_id nullable, revision | unique team,slug |
| agent_versions | team_id, agent_id, version, manifest JSONB, digest, publisher_id | unique agent,version; immutable |
| tools | slug, enabled, revision | unique slug |
| tool_versions | tool_id, version, input_schema, output_schema, adapter_key, risk, digest | unique tool,version; immutable |
| policies | team_id, slug, active_version_id, epoch, revision | unique team,slug |
| policy_versions | team_id, policy_id, version, bundle_digest, rules JSONB, publisher_id | unique policy,version; immutable |
| executions | team_id, agent_version_id, requester_id, environment_id, identity_profile_id, policy_version_id, policy_epoch, state, revision, deadline_at, limits JSONB, task_redacted, result_redacted nullable, trace_id | index team,created_at desc; state,deadline_at |
| execution_steps | team_id, execution_id, ordinal, kind, state, redacted_payload | unique execution,ordinal |
| tool_invocations | team_id, execution_id, tool_version_id, ordinal, args_redacted, args_ciphertext, digest, state, revision, dispatch_started_at nullable, outcome_redacted nullable | unique execution,ordinal; state index |
| approval_requests | team_id, invocation_id, digest, expires_at, state, revision | unique invocation_id; state,expires_at |
| approval_decisions | team_id, approval_id, approver_id, decision, reason, decided_at | unique approval_id; immutable |
| audit_events | team_id nullable, actor_type, actor_id, action, resource_type, resource_id, execution_id nullable, outcome, metadata_redacted, trace_id, sequence, previous_hash, event_hash | unique sequence; indexes team,created_at and execution_id |
| model_usage | team_id, execution_id, turn, attempt, provider, model, input_tokens, output_tokens, estimated_cost_microusd, status | unique execution,turn,attempt |
| outbox_events | aggregate_id, kind, payload, available_at, attempts, delivered_at nullable, lease_until nullable | index undelivered available_at |
| idempotency_keys | team_id, actor_id, route, key, request_digest, response_ref, expires_at | unique team,actor,route,key |
| execution_events | team_id, execution_id, seq, kind, payload_redacted | unique execution,seq; SSE cursor |
| runtime_sessions | execution_id, turn, token_hash, audience, expires_at, revoked_at nullable | unique token_hash; expiry index |

Use separate schemas/DB roles for Temporal, application, audit writer and migration. Application roles no DDL; audit writer INSERT only plus locked append procedure, read role separate. Hash chain serializes via locked head row; external periodically signed/checkpointed digest required for tamper evidence against DB admins. Store only redacted audit/event payloads. Encrypt exact invocation arguments with envelope key; never put raw args in workflow history. Retention proposed: execution outputs 30 days, usage 90, audit 365; deletion jobs documented, legal hold overrides; immutable audit archives lifecycle managed separately. Add DB row-level security defense-in-depth for scoped tables with transaction-local context, no BYPASSRLS for request roles; test connection-pool reset. Internal worker identities use explicit scoped operations, not human RLS bypass. Index every FK used for joins; migration rollback/restore rehearsed.

## Migration baseline

Revision `0001` creates the application tables in the `agentops` schema.
Roles are provisioned separately. The migration login owns the schema.
The control API's team policies require both a selected team and an active
database membership for the verified actor. Service roles can access their
granted tables only within an explicit transaction-local team scope.

Version pointers reference a version of the same parent and team. Approval
requests reference the invocation's exact digest. The audit writer can
append within scope through the protected procedure. The audit reader can
read within active membership.

Revision `0006` serializes append through a locked chain head. It binds each
row's sequence, previous hash, fields, and UTC timestamp to its SHA-256 hash.
It preserves existing rows and refuses upgrade if their chain cannot be
verified. The dedicated audit reader can verify the full chain and receives
only a boolean result from that check. External signed checkpoints remain
scheduled for AO-025.

The worker claims bounded batches with skip-locked selection and expiring
lease tokens. A stale token cannot acknowledge a delivery. Database consumers
commit their effects and deduplication receipt in the same transaction.
External consumers use stable operation identifiers and reconcile ambiguous
results. Terminal delivery failures remain available for inspection.

Run `make db-test` to validate clean upgrade, downgrade and reapply in a
disposable PostgreSQL project, plus cross-team RLS and foreign-key rejection,
pool reset, role escalation, and append-only audit privileges.
`make events-test` also covers rollback, tampering, and duplicate delivery.
