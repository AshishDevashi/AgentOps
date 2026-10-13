# Final release status

**1.0.0-rc.1 is a local functional release candidate.** A hosted staging
candidate requires resolved image findings, protected CI validation and
an approved account, cost and security review. Production release requires live
staging, load and recovery evidence, independent security review, and
human release approval.

| Maturity level | Status |
|---|---|
| Local functional release candidate | PASS. Versioned package metadata, repeatable fake-mode execution and local evidence. |
| Staging deployment candidate | BLOCKED by image and module security gates and pending hosted CI. |
| AWS-validated staging release | BLOCKED. Deployment, privileges, provider integration and teardown are NOT RUN. |
| Production-ready release | BLOCKED. Requires sustained SLO evidence, recovery and failover, independent security review and approval. |

## Ticket acceptance matrix

| Ticket | Status | Evidence |
|---|---|---|
| AO-001 foundation | PASS locally, owner accepted | [Review](../adr/AO-001_REVIEW.md) |
| AO-002 Compose | PASS locally, owner accepted | [Review](../adr/AO-002_REVIEW.md) |
| AO-003 database | PASS locally | [Migrations and RLS](TEST_EVIDENCE.md#ao-003) |
| AO-004 identity | PASS locally | [OIDC and authorization](TEST_EVIDENCE.md#ao-004) |
| AO-005 registry | PASS locally | [Manifest and immutable versions](TEST_EVIDENCE.md#ao-005) |
| AO-006 tools | PASS locally | [Catalog and fake wire contracts](TEST_EVIDENCE.md#ao-006) |
| AO-007 policies | PASS locally | [Versioned OPA and outage denial](TEST_EVIDENCE.md#ao-007) |
| AO-008 audit and outbox | PASS locally | [Atomicity and replay](TEST_EVIDENCE.md#ao-008) |
| AO-009 execution API | PASS locally | [Quota, idempotency and SSE](TEST_EVIDENCE.md#ao-009) |
| AO-010 runner identity | PASS locally | [Session and task binding](TEST_EVIDENCE.md#ao-010) |
| AO-011 model adapters | PASS locally | [Stubbed and fake model contracts](TEST_EVIDENCE.md#ao-011) |
| AO-012 Temporal | PASS locally | [Replay and cancellation](TEST_EVIDENCE.md#ao-012) |
| AO-013 gateway | PASS locally | [Authorization and decisions](TEST_EVIDENCE.md#ao-013) |
| AO-014 approvals | PASS locally | [Independent and expiring approval](TEST_EVIDENCE.md#ao-014) |
| AO-015 dispatch | PASS locally | [Faults and reconciliation](TEST_EVIDENCE.md#ao-015) |
| AO-016 AWS tools | PASS with SDK stubs | [Fixed operations and scopes](TEST_EVIDENCE.md#ao-016) |
| AO-017 telemetry | PASS locally | [Trace links, logs and metrics](TEST_EVIDENCE.md#ao-017) |
| AO-018 portal registry | PASS locally | [Browser acceptance](TEST_EVIDENCE.md#ao-018) |
| AO-019 portal workflow | PASS locally | [Browser operations](TEST_EVIDENCE.md#ao-019) |
| AO-020 reference agents | PASS in fake mode | [Five scenarios](TEST_EVIDENCE.md#ao-020) |
| AO-021 security matrix | PASS locally | [Race and rollback negatives](TEST_EVIDENCE.md#ao-021) |
| AO-022 state and network | PASS with mock plans | [Foundation validation](TEST_EVIDENCE.md#ao-022) |
| AO-023 compute and data | PASS locally | [Workload plans and image builds](TEST_EVIDENCE.md#ao-023) |
| AO-024 deployment pipeline | PASS syntax and mocked IAM; hosted NOT RUN | [Federated pipeline](TEST_EVIDENCE.md#ao-024) |
| AO-025 archive and operations | PASS locally | [Signed archive and restore](TEST_EVIDENCE.md#ao-025) |
| AO-026 AWS staging | BLOCKED | [Authorization and deployment](../runbooks/AWS_STAGING.md) |
| AO-027 performance and recovery | PASS local latency and recovery. FAIL strict 50 RUNNING target. AWS BLOCKED. | [Benchmark](../BENCHMARK.md) |
| AO-028 release and academic evidence | PASS local install, demo and evidence packaging. Final release BLOCKED. | [Academic material](../academic/ACADEMIC_REPORT.md) |

## Acceptance and maturity

| Criterion | Result |
|---|---|
| Locked build, Compose persistence, reset guard and five reference agents | PASS locally. Clean archive install, persistent synthetic row after restart, three Chromium journeys and one full automated demo. [Commands](TEST_EVIDENCE.md#ao-028-final-local-commands) |
| Demonstration recording and academic documentation | PASS locally. Operator and approver browser recordings, remediation screenshots, report, diagrams, and examiner guide. [Demo guide](../academic/DEMO_GUIDE.md) |
| Authorization, approvals, recovery and backup integrity | PASS locally. 80 security regression checks, seven targeted resilience checks and one isolated signed archive restore. [Commands](TEST_EVIDENCE.md#ao-028-final-local-commands) |
| Core line coverage of at least 80% | PASS. 83.02% from 113 Python tests. [Coverage command](TEST_EVIDENCE.md#ao-028-final-local-commands) |
| Local performance | PASS Control API and policy p95 targets. FAIL strict 50 simultaneous RUNNING target, peak 42. [Benchmark](../BENCHMARK.md) |
| Container build and SBOM | PASS locally. 14 native ARM64 builds, 14 vulnerability reports, 14 CycloneDX SBOMs. |
| Release image high and critical gate | FAIL. No critical findings after remediation. 411 high finding instances across 12 images. |
| Terraform format, validation, default-root scan and mock plan | PASS locally. 21 mock cases, no AWS credential use. |
| Terraform standalone module scan | FAIL with two high scanner findings on intended ALB placement and log encryption. Pending independent review. |
| Hosted CI and native Linux hardware | NOT RUN. ARM64 builds used Docker Desktop's Linux VM. Emulated AMD64 runner import passed. |
| Live provider, deployment, network, IAM and teardown | BLOCKED and NOT RUN |
| Independent external security and production approval | BLOCKED |
| Production final tag or remote publication | NOT APPLICABLE to this local candidate. Release authorization is pending. |

## Architecture compliance

The implementation follows the 19 [accepted ADRs](../adr/DECISIONS.md).

| Decisions | Implemented boundary and evidence |
|---|---|
| ADR-001, 003, 006, 017 | Typed OpenAI-compatible, Bedrock and fake adapters with published YAML manifests and deterministic local providers. SDK and provider wire checks passed. Paid endpoints remain NOT RUN. |
| ADR-002, 005, 013 | Disposable Compose services and distinct Fargate tasks per model turn. Real local subprocess and mocked task placement passed. Effective AWS isolation remains NOT RUN. |
| ADR-004, 015, 018 | React/FastAPI monorepo with BFF OIDC and one organization. Real Keycloak journeys and cross-team denial passed. |
| ADR-007 | Apache 2.0 license retained. [License](../../LICENSE) |
| ADR-008, 009, 010, 016 | Temporal, OPA and PostgreSQL with immutable versions, scoped transactions and live policy checks. Replay, stale policy, outbox rollback and recovery passed. |
| ADR-011, 012, 014 | Gateway-only credentials, installed adapters, approval-bound dispatch and manual UNKNOWN reconciliation. Stubbed IAM inputs and local replay and ambiguous writes passed. Live permissions remain NOT RUN. |
| ADR-019 | Separate signer, archive and read-only credential. Byte modification and key mismatch were rejected. Cloud delivery remains NOT RUN. |

See the [security assessment](../security/FINAL_ASSESSMENT.md),
[final test evidence](TEST_EVIDENCE.md) and
[release notes](../release/RELEASE_NOTES.md) for findings and commands.

## Human actions

Resolve the image findings and review the residual operational risks.
Choose the staging identity provider, account, region, quotas and cost.
Authorize the specific sandbox workflow, verify hosted CI and the
staging acceptance matrix, and arrange an independent security review.
Review production SLO, Temporal HA, rollback and cloud recovery before
authorizing publication.
