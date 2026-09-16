# Current state

| Field | State |
|---|---|
| Current ticket | AO-004 OIDC and RBAC |
| Completed tickets | AO-001, AO-002, AO-003 |
| Pending tickets | AO-004 through AO-012 |
| Latest Git commit | HEAD, `feat(AO-003): implement database schema and tenant isolation` |
| Architecture decisions | PostgreSQL and Alembic. Forced RLS, transaction-local scope, and separated service roles. Other accepted ADRs unchanged. |
| Test status | AO-003 five PostgreSQL tests passed. Full batch regression pending. |
| Known defects | Temporal workflow ID wording requires resolution before AO-012. |
| Unresolved blockers | None for AO-004. |
| Next action | Implement Keycloak OIDC, server sessions, CSRF, and membership authorization. |
