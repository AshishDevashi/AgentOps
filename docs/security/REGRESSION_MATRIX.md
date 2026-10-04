# Batch 02 security regression

Test identities, credentials, provider responses, and targets are synthetic.
PostgreSQL, Keycloak, OPA, and Temporal integration checks use real local
services. The browser uses the same BFF routes as the portal.

| Requirement | Expected behavior | Verification |
|---|---|---|
| FR-01, FR-13 | Invalid, expired, wrong-audience, or replayed credentials fail. Caller claims confer no roles. Inactive memberships and outsider reads fail. | `make identity-test runner-test gateway-test execution-test` |
| FR-01, FR-02 | Transaction-local RLS survives pooled reuse. Cross-team foreign keys, writes, lists, versions, approvals, workspace, usage, audit, and SSE are denied. | `make db-test registry-test security-regression execution-test` |
| FR-02, FR-04 | Strict YAML and JSON reject duplicates, aliases, code, URLs, role ARNs, unknown tools and extra arguments. Published bindings stay immutable. | `make registry-test tool-test gateway-test` |
| FR-04, FR-05 | Untrusted proposals cannot select an arbitrary method, role, region, or resource. Disabled agents and stale or unavailable policy cannot dispatch. | `make gateway-test policy-test security-regression demo` |
| FR-04, FR-10 | Schema-invalid responses stay out of model context. Credential-like output is redacted. An audit failure rolls back the dispatch claim and approval consumption. | `make security-regression events-test` |
| FR-06, FR-13 | Unauthorized, self-approved, expired, replayed, stale, mutated or rejected approvals cannot dispatch. Concurrent decisions and cancellation preserve the journal. | `make approval-test dispatch-test security-regression e2e` |
| FR-03, FR-06 | Duplicate calls dispatch once. A crash after claim or provider response preserves UNKNOWN. Reconciliation cannot trigger another provider call. | `make dispatch-test workflow-test security-regression` |
| FR-07 | The runner gets no AWS permissions or Docker socket. The SDK accepts only a registered role and exact resource scope. Expired sessions cannot reach SDK operations. | `make runner-test aws-tool-test`. Effective cloud IAM remains an AO-026 check. |
| FR-08, FR-09 | Invalid and parallel model results fail. Exhausted budgets and uncertain provider usage remain bounded. | `make model-test workflow-test` |
| FR-10, FR-11 | Audit mutations fail. Traces omit SQL, approval reasons and task content. Metric labels use finite vocabularies. Telemetry outages preserve default deny. | `make db-test events-test telemetry-test workflow-test e2e` |
| FR-14 | Five reference agents use the real authorization path. A forbidden resource and rejected reboot never reach the fake write. | `make reference-test demo` |
| Supply chain | Source and Git scans cover secrets. Locked Python and pnpm dependencies are checked against security advisories. | `make security` |

The test evidence records the observed results. Real AWS identity and
network negatives, load tests, backup restores, and hosted CI require
their corresponding release tickets or infrastructure access.
[Batch test evidence](../progress/TEST_EVIDENCE.md)
