# HTTP and internal contracts
Base `/api/v1`, JSON UTF-8, OIDC browser session via BFF secure HttpOnly SameSite cookie; CSRF token + Origin validation for writes. Internal routes private, distinct audience workload authentication. All public resource access scoped by membership. Lists cursor pagination `limit` default 25 max 100, `cursor` opaque signed, `team_id` required for collection routes. Responses `{data: ..., next_cursor: null}` for lists. Single objects returned directly. Errors RFC 9457 style `type,title,status,detail,code,request_id`; no secrets. 401 unauthenticated, 403 role denial, 404 inaccessible resource, 409 stale revision/idempotency mismatch, 422 validation, 429 limits, 503 unavailable. POST mutations require Idempotency-Key (UUID), same key+body returns original, different body 409. If-Match revision on mutable updates. ISO8601 UTC, UUID strings, reject unknown fields. Rate limit by user/team, 60 requests/minute baseline; stricter execution submission quota.

| Method/path | Input | Success | Permission |
|---|---|---|---|
| GET /me | none | user, memberships | authenticated |
| GET /agents | team_id,cursor | Agent summaries | viewer |
| POST /agents | team_id, slug, name | 201 Agent | developer |
| GET /agents/{id} | none | Agent + current version | viewer |
| POST /agents/{id}/versions | manifest | 201 AgentVersion | developer (within admin-approved profiles/tools) |
| POST /agents/{id}/disable | reason, If-Match | 200 Agent | admin |
| POST /agents/{id}/enable | reason, If-Match | 200 Agent | admin |
| GET /executions | team_id,state,cursor | Execution list | operator/viewer |
| POST /executions | team_id,agent_version_id,environment_id,task,limits optional | 202 Execution | operator |
| GET /executions/{id} | none | Execution + summary | viewer |
| GET /executions/{id}/events | Last-Event-ID | SSE | viewer |
| POST /executions/{id}/cancel | reason | 202 Execution | operator (own) or admin |
| POST /executions/{id}/invocations/{invocation}/reconcile | outcome, reason, If-Match | 201 immutable reconciliation receipt | admin |
| GET /tools | team_id | approved ToolVersion list | viewer |
| GET /policies | team_id | policy versions | auditor/admin |
| POST /policies | team_id,slug,rules | 201 draft/version | admin |
| POST /policies/{id}/activate | version_id, If-Match | 200 policy | admin |
| POST /policies/evaluate | team_id, policy_version_id, synthetic input | decision, reason codes | admin/auditor |
| GET /approvals | team_id,state,cursor | Approval list | approver/auditor |
| GET /approvals/{id} | none | Approval with exact normalized arguments | approver/auditor |
| POST /approvals/{id}/approve | digest, reason, If-Match | 200 Approval | independent approver |
| POST /approvals/{id}/reject | digest, reason, If-Match | 200 Approval | independent approver |
| GET /audit/events | team_id,from,to,execution_id,cursor | redacted audit | auditor/admin |
| GET /usage | team_id,from,to | aggregated token/cost | operator/admin |

Execution request example: `{ "team_id":"<uuid>", "agent_version_id":"<uuid>", "environment_id":"<uuid>", "task":"Investigate sandbox health" }`. Response `{ "id":"<uuid>", "state":"QUEUED", "revision":1, "created_at":"2026-12-01T12:00:00Z" }` (additional immutable identifiers included). Approval input digest is hex SHA-256; reason 1–1000 chars. SSE events `id: <sequence>` and `event: execution.state|tool.decision|approval.updated|execution.result`; data contains execution_id, seq, timestamp, redacted payload. Resume from last ID; if retained cursor missing, return 410 and reload snapshot. Recheck membership on stream reconnect and every 30s; heartbeat 15s. No prompts/credentials in SSE.

### Browser identity

`GET /api/v1/auth/login` starts an authorization-code flow with S256 PKCE.
`GET /api/v1/auth/callback` consumes a one-time state and rotates the server
session after the ID token is verified. `GET /api/v1/me` also returns a
session-bound `csrf_token`. Send it in `X-CSRF-Token` with the configured
`Origin` on writes. `POST /api/v1/auth/logout` revokes the session and
clears its cookie.

### Agent publication

Submit the manifest directly as JSON or YAML to the versions route. It must
fit within 64 KiB. The service resolves the profile and policy in the agent's
team, checks each tool grant and installed version, then commits the immutable
version and current pointer together. The digest uses RFC 8785 JSON regardless
of input format. List cursors are bound to the selected team.

### Execution submission and streams

Optional limits use the manifest's `maxToolCalls`, `maxModelTurns`,
`maxTotalTokens`, `maxActiveSeconds`, and `maxElapsedSeconds` names. Each
provided value must stay within its published ceiling. Admission serializes
the team and global concurrency checks and caps new submissions per team.
The API persists redacted task text and emits identifier-only commands.
Cancellation requires `If-Match`. Queued executions cancel immediately,
while active executions enter `CANCELLING` for worker reconciliation.

The event stream rechecks the session and membership during each poll.
Team routes apply a 60-request window per actor and team to accepted operations.

## Internal interface

AO-013 implements proposal authorization at
`POST /internal/invocations/{team}/{execution}/{ordinal}`. The request has
an empty body and a method- and path-bound worker proof. The gateway loads
the proposal arguments separately from the worker. The response carries the
journal state. Unknown or inaccessible proposals return 404.

`POST /internal/invocations/{team}/{execution}/{ordinal}/approval` reloads
the approval's ID, persisted state, and expiry through the same worker
authentication mechanism. Human approval writes use the BFF session,
CSRF, idempotency key, and expected revision.

`POST /internal/invocations/{team}/{execution}/{ordinal}/dispatch` claims
the invocation or returns its existing journal state. The same proof
mechanism authenticates the worker. Timeline event types now include
`tool.dispatch` and `tool.reconciled` with references and status only.
`POST /internal/turns/{id}/model` runner scoped token, message refs, model request; proxy loads configuration server-side, returns typed response. `POST /internal/turns/{id}/result` runner submits decision with turn nonce; one committed result per turn. `GET /internal/turns/{id}/context` returns bounded redacted task/context. `POST /internal/invocations` worker proposes stable ordinal and args; `POST /internal/invocations/{id}/dispatch` worker requests dispatch; gateway independently loads exact authorized state. `GET /internal/invocations/{id}` worker status; `POST /internal/invocations/{id}/reconcile` admin-mediated via control API (no external repeat). No public route for internal APIs. Publish OpenAPI 3.1 in implementation, generate TS client, validate schema compatibility in CI. Health `/livez` process; `/readyz` dependency readiness; neither exposes secrets.

## Generated release contract

Use the [OpenAPI 3.1 document](../contracts/control-api.openapi.json) for
the implemented HTTP operations, status codes and response models.
`make portal-contract-check` verifies it and the generated TypeScript
client against the Control API. Internal runner and worker endpoints
have a separate workload identity boundary and stay outside the public
contract.
