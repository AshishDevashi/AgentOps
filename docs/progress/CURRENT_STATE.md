# Current state

| Field | State |
|---|---|
| Current ticket | AO-021 security regression |
| Completed tickets | AO-001 through AO-020 locally verified. AO-001 and AO-002 accepted by the owner. |
| Pending tickets | AO-021 and AO-022 authorized. |
| Latest Git commit | HEAD, `feat(AO-020): run five synthetic reference agents end to end` |
| Architecture decisions | ADR-001 through ADR-019 preserved. Reference scenarios use scoped synthetic identities and the same gateway as other runs. |
| Test status | AO-013 through AO-020 targeted checks passed. The demo recorded one approved fake reboot, zero rejected reboots, and a real local trace and metric. |
| Known defects | Starlette emits an HTTPX TestClient deprecation warning. |
| Unresolved blockers | No local batch blocker. Hosted CI, native Linux, and live provider and AWS checks remain unverified. |
| Next action | Verify the threat matrix, transaction races, team boundaries, and security failure behavior. |
