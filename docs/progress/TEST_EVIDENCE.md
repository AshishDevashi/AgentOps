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
