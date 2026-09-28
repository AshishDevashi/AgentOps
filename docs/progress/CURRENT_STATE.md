# Current state

| Field | State |
|---|---|
| Current ticket | AO-015 dispatch and reconciliation |
| Completed tickets | AO-001 through AO-014 locally verified. AO-001 and AO-002 accepted by the owner. |
| Pending tickets | AO-015 through AO-022 authorized. |
| Latest Git commit | HEAD, `feat(AO-014): persist and resume independent approvals` |
| Architecture decisions | ADR-001 through ADR-019 preserved. The gateway owns invocation bindings. Temporal durably waits for approvals. |
| Test status | The Batch 01 integration rerun passed all 26 tests. AO-013 and AO-014 targeted checks passed, including real Temporal worker restart during approval. |
| Known defects | Starlette emits an HTTPX TestClient deprecation warning. |
| Unresolved blockers | No local batch blocker. Hosted CI, native Linux, and live provider and AWS checks remain unverified. |
| Next action | Add gateway revalidation, dispatch claims, synthetic execution, and reconciliation. |
