# Current state

| Field | State |
|---|---|
| Current ticket | AO-017 telemetry |
| Completed tickets | AO-001 through AO-016 locally verified. AO-001 and AO-002 accepted by the owner. |
| Pending tickets | AO-017 through AO-022 authorized. |
| Latest Git commit | HEAD, `feat(AO-016): scope fixed AWS adapters with STS` |
| Architecture decisions | ADR-001 through ADR-019 preserved. AWS sessions are gateway-only, scoped to fixed methods and deployment-owned role mappings. |
| Test status | The Batch 01 integration rerun and AO-013 through AO-016 targeted checks passed. AWS methods ran through SDK stubs. |
| Known defects | Starlette emits an HTTPX TestClient deprecation warning. |
| Unresolved blockers | No local batch blocker. Hosted CI, native Linux, and live provider and AWS checks remain unverified. |
| Next action | Implement bounded telemetry and the approved local observability stack. |
