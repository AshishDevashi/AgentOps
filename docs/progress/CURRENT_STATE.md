# Current state

| Field | State |
|---|---|
| Current ticket | AO-008 |
| Completed tickets | AO-001 through AO-007 |
| Pending tickets | AO-008 through AO-012 |
| Latest Git commit | HEAD, `feat(AO-007): evaluate versioned policies through OPA` |
| Architecture decisions | Accepted ADR-001 through ADR-019. Separate runtime roles, forced PostgreSQL RLS, and verified membership. Detailed decisions are in ticket evidence. |
| Test status | AO-007 targeted acceptance passed. Full batch regression pending. |
| Known defects | Temporal workflow ID wording requires resolution before AO-012. |
| Unresolved blockers | None for the next ticket. |
| Next action | Implement append-only audit, outbox leases, and delivery. |
