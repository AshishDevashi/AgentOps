# Current state

| Field | State |
|---|---|
| Current ticket | AO-012 |
| Completed tickets | AO-001 through AO-011 |
| Pending tickets | AO-012 through AO-012 |
| Latest Git commit | HEAD, `feat(AO-011): reserve token budgets and validate three provider adapters` |
| Architecture decisions | Accepted ADR-001 through ADR-019. Separate runtime roles, forced PostgreSQL RLS, and verified membership. Detailed decisions are in ticket evidence. |
| Test status | AO-011 targeted acceptance passed. Full batch regression pending. |
| Known defects | Temporal workflow ID wording requires resolution before AO-012. |
| Unresolved blockers | None for the next ticket. |
| Next action | Implement the durable Temporal turn loop and verify crash recovery before the batch boundary. |
