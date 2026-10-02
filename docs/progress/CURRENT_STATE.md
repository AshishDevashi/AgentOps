# Current state

| Field | State |
|---|---|
| Current ticket | AO-020 reference agents |
| Completed tickets | AO-001 through AO-019 locally verified. AO-001 and AO-002 accepted by the owner. |
| Pending tickets | AO-020 through AO-022 authorized. |
| Latest Git commit | HEAD, `feat(AO-019): connect execution and approval operations to the portal` |
| Architecture decisions | ADR-001 through ADR-019 preserved. Portal writes and authorization remain on the BFF origin. |
| Test status | AO-013 through AO-019 targeted checks passed. Browser journeys exercised registry, live SSE resume, approvals, expiry, cancellation, and OPA preview. |
| Known defects | Starlette emits an HTTPX TestClient deprecation warning. |
| Unresolved blockers | No local batch blocker. Hosted CI, native Linux, and live provider and AWS checks remain unverified. |
| Next action | Add five reference manifests, deterministic model fixtures, and the synthetic demonstration. |
