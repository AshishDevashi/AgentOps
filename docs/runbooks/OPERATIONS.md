# Operational runbooks
## Local setup
Follow the [foundation checks](../../README.md#foundation-checks) to install the
locked toolchain and run the current checks. Copy `.env.example` to `.env` to
prepare local fake mode.

After the Compose baseline and reference agents are implemented, install Docker
Compose, run `make up` and `make demo`, and verify readiness and login with
seeded local-only users. Reset only synthetic DB data with explicit local
confirmation. `make down` will preserve volumes by default.
## Staging deploy
Confirm account/region, quota, model access, budget and sandbox tags. Bootstrap remote state; run fmt/validate/plan, review IAM/network/cost, manual apply via approved environment; run migrations then smoke tests. Deploy digest, verify readiness, audit and traces. Roll back app to prior compatible digest; DB restore or forward fix, never blindly downgrade migrations. Destroy staging after approval and check residual charges.
## Incident response
Disable affected agent/profile, revoke runner sessions, stop new dispatch, cancel active runs, preserve audit/CloudTrail, rotate secrets if exposure suspected. Do not delete evidence. Identify execution and trace, inspect gateway/OPA and AWS request IDs. UNKNOWN write: freeze invocation, check CloudTrail/resource state, document independent reconciliation; no automatic replay. OPA outage: keep writes blocked, restore pinned bundle, verify deny tests before resuming. DB outage: reject dispatch, restore from backup if needed, reconcile outbox and Temporal state before resuming. Provider outage: pause new runs, enforce budget and retry bounds. Backup restore quarterly proposed: restore isolated DB, validate counts/checkpoints, measure RPO/RTO; never restore over live DB without plan.
