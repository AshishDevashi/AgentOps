# Runtime and durable workflow
Temporal workflow deterministic: no DB, network, clock or random calls except workflow primitives; all I/O in Activities. Workflow history contains IDs and sanitized status only; fetch context through activities/runner endpoints; configure payload encryption if sensitive payload unavoidable. Start through outbox, workflow ID `execution:<uuid>`; worker uses idempotent DB updates. Orchestration: check enabled/limits -> launch turn -> proxy obtains typed model response -> persist result -> if final, validate/redact and finish; if tool call, create invocation -> policy evaluation -> deny feedback, approval wait or dispatch -> sanitized result reference -> next turn. One tool call per model response for v1; reject parallel calls rather than implicitly execute. Tool data labeled untrusted; no model chain-of-thought capture. Model result union `final(text)` or `tool_call(name,version,arguments)`; invalid response max one repair attempt then fail. Model adapters translate native tool APIs into union, support bounded timeouts, fake scripted fixtures. No direct model endpoint choice by agent. Proxy uses configured TLS provider endpoint, secret refs, allowlisted model, records reserved budget and actual usage; fail closed if usage cannot be bounded. Estimate maximum input+output before call; reserve under DB lock; uncertain billed attempts remain charged against budget until reconciled.

Temporal timers for approval and overall deadline; active clock excludes wait but includes model/tool work. Signals contain approval IDs only, treated as wake hints; reload committed state. Outbox publishes after transaction commit; retry delivery at least once, dedupe by event UUID. On worker crash replay; on orphan ECS task reconciliation stops expired task; on cancelled workflow revoke runner token and stop task. Activity defaults: reads max 3 attempts exponential backoff 1–10s, timeout 30s; model attempts max 2 when safe within budget; external writes no blind retry after dispatch starts. All task launches tagged execution ID, turn, TTL; ECS client token stable for same launch. Enforce one active turn per execution, team concurrency default 5/global 50. Cancellation and policy invalidation check before dispatch; external action already dispatched may complete, record truthful outcome.

AO-011 derives the model, bounded messages, and schemas from the authorized
turn. The gateway reserves a conservative input estimate and a capped output
allowance under the execution lock. It records actual reported usage when
within bounds and retains the reserved charge for an uncertain outcome.
The fixed runner retries one rejected output only when the proxy has recorded
bounded usage. A successful or uncertain attempt cannot be repeated in the
same turn. The local gateway uses the deterministic fake catalog. The
OpenAI-compatible and Bedrock adapters have offline wire-contract tests.

AO-012 uses the explicit architecture format `execution:<uuid>` for Temporal
deduplication. Workflow history carries the execution and team identifiers,
ordinals, timing bounds, and outcome codes. Activities load user data from
PostgreSQL and apply the configured scope before accessing the runner.

The worker handles start and cancel commands through leased outbox delivery.
On restart it resumes a committed turn result without asking the provider
again. An uncertain attempt retains its model reservation. Until the
gateway authorization ticket is implemented, each tool proposal receives a
structured denial and counts toward the execution's tool budget. No external
tool is dispatched in this batch.
