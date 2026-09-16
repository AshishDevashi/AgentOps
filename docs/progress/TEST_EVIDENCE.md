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
