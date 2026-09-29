# Current state

| Field | State |
|---|---|
| Current ticket | AO-016 AWS tool adapters |
| Completed tickets | AO-001 through AO-015 locally verified. AO-001 and AO-002 accepted by the owner. |
| Pending tickets | AO-016 through AO-022 authorized. |
| Latest Git commit | HEAD, `feat(AO-015): claim tool dispatch and reconcile uncertainty` |
| Architecture decisions | ADR-001 through ADR-019 preserved. The gateway claims dispatch before executing fixed adapters. UNKNOWN invocations retain their dispatch state after reconciliation. |
| Test status | The Batch 01 integration rerun passed all 26 tests. AO-013 through AO-015 targeted checks passed, including dispatch crash boundaries and Temporal approval recovery. |
| Known defects | Starlette emits an HTTPX TestClient deprecation warning. |
| Unresolved blockers | No local batch blocker. Hosted CI, native Linux, and live provider and AWS checks remain unverified. |
| Next action | Add fixed AWS tool methods and scoped STS assumption with SDK stubs. |
