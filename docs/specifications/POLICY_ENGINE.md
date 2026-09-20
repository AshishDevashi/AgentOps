# Policy engine
OPA evaluates server-created input (never raw model claims): subject IDs, execution and team, agent/tool versions, environment, normalized resource metadata, active policy epoch, risk and usage. Output strict `{decision: allow|deny|require_approval, reason_codes: [string], policy_version: string}`. Undefined, malformed, timeout, stale bundle or unavailable -> deny. Default deny. Deny overrides approval overrides allow. Gateway invariant checks independent of OPA. Authoring uses constrained rules DSL compiled to reviewed Rego; do not accept arbitrary user Rego in v1. Rule fields tool/version, decision, environments, resource aliases/tags; no user-controlled evaluation code. Validate resource metadata from trusted AWS lookup, deny unknown. Mandatory high-risk approval and critical deny cannot be overridden. Policy activation increments epoch, invalidates pending approvals and blocks stale executions at next dispatch; user starts new execution using current version. Bundle digest verified on startup/activation; version mismatch deny; publish activation only after OPA ready. Audit reason codes not sensitive values.

Example rules: allow list_instances in sandbox; allow get_metrics for tagged instances; require_approval reboot for tagged instance in sandbox; deny all else. Tests: no rule, explicit deny conflict, cross-team, unknown resource metadata, unavailable OPA, stale epoch, high-risk allow coerced approval, critical deny, over-budget. Policy evaluation preview is side-effect free and uses synthetic inputs only.

AO-007 normalizes DSL rules into an immutable data document consumed by the
reviewed Rego evaluator. The rule digest binds the evaluator version and the
normalized document. Policy activation verifies the stored digest, probes
OPA, advances the epoch, and invalidates outstanding approvals in one database
transaction. Preview verifies the same digest and returns a denial when OPA
is unavailable or returns a stale or malformed decision.

The Control API uses the deployment-owned `AGENTOPS_OPA_ORIGIN`. Tests make
OPA accessible on a disposable loopback port. The normal Compose stack
keeps OPA unpublished. Run `make policy-test` for OPA and PostgreSQL checks.
