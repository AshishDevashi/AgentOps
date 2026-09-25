# Batch 01 test evidence

The owner accepted the prior local [AO-001](../adr/AO-001_REVIEW.md) and
[AO-002](../adr/AO-002_REVIEW.md) evidence. Docker Engine 29.8.2 was reachable
at the batch start. Batch-specific checks are recorded at each ticket boundary.

## AO-003

- PASS `make db-test`. Five tests against PostgreSQL 17.12 passed in 6.76 s.
  Covers clean upgrade, downgrade and reapply, cross-team FK and RLS rejection,
  pooled context reset, runtime role escalation and DDL denial, audit read and
  write role separation, and append-only behavior.
- Initial runs caught ambiguous fixture parameter types and an overly broad
  invocation of the membership policy helper. Corrected both and reran.

## AO-004

PASS `make identity-test`. Seven tests passed in 25.83 s against real Keycloak and PostgreSQL plus signed-token negatives. Covers code and PKCE, session rotation, issuer, audience, signature, expiry, nonce, CSRF, inactive membership, cross-team denial, and role escalation. The loopback IdP sets Secure cookies. The test client emulates browser cookie handling only on the pinned loopback origin. Starlette reports a test-client deprecation warning for HTTPX.

## AO-005

PASS `make registry-test` equivalent pytest invocation. 11 passed in 7.02 s. Verified duplicate YAML keys, custom tags and aliases, unexpected URL, code and ARN fields, catalog rejection, JSON/YAML digest parity, profile grants, cross-team denial, exact mutation replay, revision conflicts, and immutable published versions on real PostgreSQL. Initial fixture used an unbound JSON literal and was corrected.

## AO-006

PASS `make tool-test`. 10 passed in 7.06 s. Seven adapter schema-parity cases, malformed input/output and unknown versions, immutable synthetic invocation replay, generated snapshot parity, and real PostgreSQL catalog grants. Renamed a duplicate pytest module basename and reran.

## AO-007

PASS `make compose-config` and policy-test equivalent pytest invocation, 7 passed in 14.84 s. Real OPA checked deny precedence, cross-team input, missing rules, resource metadata, exhausted budget, critical tools, high-risk mandatory approval, and outage. Activation was verified to preserve its epoch when OPA was down. Five wire tests rejected stale epoch, version and evaluator identity, undefined output, and malformed output.

## AO-008

PASS `make events-test`. Seven tests passed in 7.05 s on real PostgreSQL. Verified mutation rollback removes the audit and outbox records, audit chain tamper detection and role isolation, read API team scope, and duplicate delivery plus stale-lease rejection. An initial broader run also passed the registry and OPA regressions, with its audit read failing until the test fixture was wired to the dedicated audit reader.

## AO-009

PASS `make execution-test`. Three tests passed in 7.18 s against PostgreSQL. Verified exact duplicate responses, 409 on changed requests, downsized-only budgets, redaction, concurrency and request quota, pagination, cancellation rights, SSE scope and resume, and identifier-only durable outbox commands.

## AO-010

PASS runner-test equivalent pytest invocation. Eight checks passed in 7.55 s, including real PostgreSQL and a fixed subprocess calling the private gateway over loopback. Verified expiry, wrong turn and nonce, concurrent issuance exclusion, capability replay and revocation, no dispatch route, and a minimal environment without Docker or operator credentials. AWS identity binding checks use synthetic verified claims. Live STS and ECS bootstrap validation is NOT RUN and gates staging.

## AO-011

PASS `make model-test`. Four tests passed in 7.53 s. OpenAI-compatible and Bedrock synthetic wire responses normalize to the same decision as the fake adapter. Verified parallel-call rejection, timeout, provider origin and region constraints, real PostgreSQL token budget exhaustion, uncertain billing retained, exact reservation charging, and endpoint override refusal. Live provider calls were not run.
