# Batch 01 test evidence

The owner accepted the prior local [AO-001](../adr/AO-001_REVIEW.md) and
[AO-002](../adr/AO-002_REVIEW.md) evidence. Docker Engine 29.8.2 was reachable
at the batch start. Batch-specific checks are recorded at each ticket boundary.

## AO-003

- PASS `make db-test`. Five tests against PostgreSQL 17.12 passed in 6.76 s.
  Covers clean upgrade, downgrade and reapply, cross-team FK and RLS rejection,
  pooled context reset, runtime role escalation and DDL denial, audit read and
  write role separation, and append-only behavior.
- Initial runs caught ambiguous fixture parameter types and an overly broad
  invocation of the membership policy helper. Corrected both and reran.

## AO-004

PASS `make identity-test`. Seven tests passed in 25.83 s against real Keycloak and PostgreSQL plus signed-token negatives. Covers code and PKCE, session rotation, issuer, audience, signature, expiry, nonce, CSRF, inactive membership, cross-team denial, and role escalation. The loopback IdP sets Secure cookies. The test client emulates browser cookie handling only on the pinned loopback origin. Starlette reports a test-client deprecation warning for HTTPX.

## AO-005

PASS `make registry-test` equivalent pytest invocation. 11 passed in 7.02 s. Verified duplicate YAML keys, custom tags and aliases, unexpected URL, code and ARN fields, catalog rejection, JSON/YAML digest parity, profile grants, cross-team denial, exact mutation replay, revision conflicts, and immutable published versions on real PostgreSQL. Initial fixture used an unbound JSON literal and was corrected.

## AO-006

PASS `make tool-test`. 10 passed in 7.06 s. Seven adapter schema-parity cases, malformed input/output and unknown versions, immutable synthetic invocation replay, generated snapshot parity, and real PostgreSQL catalog grants. Renamed a duplicate pytest module basename and reran.

## AO-007

PASS `make compose-config` and policy-test equivalent pytest invocation, 7 passed in 14.84 s. Real OPA checked deny precedence, cross-team input, missing rules, resource metadata, exhausted budget, critical tools, high-risk mandatory approval, and outage. Activation was verified to preserve its epoch when OPA was down. Five wire tests rejected stale epoch, version and evaluator identity, undefined output, and malformed output.

## AO-008

PASS `make events-test`. Seven tests passed in 7.05 s on real PostgreSQL. Verified mutation rollback removes the audit and outbox records, audit chain tamper detection and role isolation, read API team scope, and duplicate delivery plus stale-lease rejection. An initial broader run also passed the registry and OPA regressions, with its audit read failing until the test fixture was wired to the dedicated audit reader.

## AO-009

PASS `make execution-test`. Three tests passed in 7.18 s against PostgreSQL. Verified exact duplicate responses, 409 on changed requests, downsized-only budgets, redaction, concurrency and request quota, pagination, cancellation rights, SSE scope and resume, and identifier-only durable outbox commands.

## AO-010

PASS runner-test equivalent pytest invocation. Eight checks passed in 7.55 s, including real PostgreSQL and a fixed subprocess calling the private gateway over loopback. Verified expiry, wrong turn and nonce, concurrent issuance exclusion, capability replay and revocation, no dispatch route, and a minimal environment without Docker or operator credentials. AWS identity binding checks use synthetic verified claims. Live STS and ECS bootstrap validation is NOT RUN and gates staging.

## AO-011

PASS `make model-test`. Four tests passed in 7.53 s. OpenAI-compatible and Bedrock synthetic wire responses normalize to the same decision as the fake adapter. Verified parallel-call rejection, timeout, provider origin and region constraints, real PostgreSQL token budget exhaustion, uncertain billing retained, exact reservation charging, and endpoint override refusal. Live provider calls were not run.

## AO-012

- PASS `make workflow-test`. The final named target passed in 35.92 s.
  The test killed a real local worker after the result transaction committed,
  restarted a worker, and observed an activity retry with only one model
  charge. History omitted the task marker. A one-call budget allowed one
  denial event and zero tool invocations. An active cancel signal produced
  a cancelled execution without publishing a final result.
- An initial run could not reach Temporal through its second Docker bridge.
  Binding the service inside the container and probing its loopback listener
  resolved the issue. Host exposure remains limited to the opt-in loopback port.

## Batch regression

| Check | Result |
|---|---|
| `make bootstrap lint typecheck compose-config` | PASS. Locked bootstrap, Ruff, ESLint, Prettier, actionlint, strict mypy, TypeScript, and Compose configuration passed. |
| `make test` | PASS. 52 non-Docker tests passed in 0.93 s. |
| `make integration` | PASS. 26 integration tests passed in 139.11 s on local Docker Desktop ARM64 using PostgreSQL, Keycloak, OPA, and Temporal. |
| `make db-test identity-test registry-test tool-test policy-test` | PASS. 5, 7, 11, 10, and 7 tests passed respectively. |
| `make events-test execution-test runner-test model-test workflow-test` | PASS. 7, 3, 8, 4, and 1 tests passed respectively. |
| `make security` | PASS. Gitleaks found no leaks. Python and pnpm advisory scans reported no known vulnerabilities. |
| Generated Control API schema | PASS. OpenAPI 3.1.0 with 19 paths and zero private gateway routes. |
| Native Linux batch run, hosted CI, real providers, and AWS staging | NOT RUN. |
| Browser E2E and later-ticket gateway dispatch | NOT RUN. Outside this batch. |

Starlette reported a test-client deprecation warning for using HTTPX. The
integration tests still ran and passed.

# Batch 02 test evidence

- Batch 01 predecessor rerun: PASS `make integration`. 26 tests passed in
  124.99 s on Docker Desktop ARM64.

## AO-013

PASS `make gateway-test`. Two tests passed in 11.20 s. The integration test
used real PostgreSQL and OPA. It verified a valid regional proposal, denial
of a region mismatch and an ungranted tool, worker proof audience separation,
cross-team rejection, schema rejection, exactly three audit records across
replays, and database immutability. No tool adapter was called.

PASS `make db-test` (5 tests in 6.74 s), `make workflow-test` (1 test in
32.75 s), and `make lint typecheck test` (53 non-Docker tests).

## AO-014

- PASS `make approval-test`. Two integration tests passed in 14.77 s
  with real PostgreSQL and OPA. Verified authorization, self-approval denial,
  changed digest rejection, concurrent approve/reject, exact replay,
  transactional consumption, expiry, and cancellation invalidation.
- PASS `make workflow-test`. Two integration tests passed in 38.11 s.
  The approval was decided while the worker was stopped. A replacement
  worker resumed using the outbox signal and authoritative gateway state.
  The decision reason stayed out of Temporal history. Dispatch remained
  disabled at this ticket boundary.
- PASS `make gateway-test` (2 tests in 11.06 s), `make db-test`
  (5 tests in 6.64 s), and Ruff and strict mypy.

## AO-015

- PASS `make dispatch-test`. Two tests passed in 12.61 s using PostgreSQL and
  OPA. Concurrent duplicate delivery caused one adapter call. Rejection and
  approver revocation blocked dispatch. Simulated failures after the claim,
  during the request, and after the provider response preserved UNKNOWN
  outcomes without repeat calls. Verified administrator-only reconciliation
  and exact replay.
- PASS `make workflow-test`. Two tests passed in 38.03 s, including approved
  dispatch after a worker restart and an invocation result on the timeline.
- PASS `make lint typecheck test` (53 non-Docker tests) and `git diff --check`.
  Initial runs exposed the existing timeline event allowlist. Migration
  0013 adds the two event types, and the regression then passed.

## AO-016

PASS `make aws-tool-test`. Nine tests passed in 0.69 s. Botocore Stubber
matched all seven tools and the exact STS request. Checks included
profile/team mismatch, unregistered aliases, invalid instance ownership
or management tags, expired credentials, and the separation of metadata
and write session permissions. The SDK credential files and metadata
were unavailable to the stub tests by design.

PASS `make dispatch-test` (2 tests in 11.99 s) and `make gateway-test`
(2 tests in 10.86 s). Real STS, AWS operations, and effective staging
permissions are NOT RUN.

## AO-017

- PASS `make telemetry-test`. Two checks passed in 25.91 s for the bounded
  label test and digest-pinned Docker stack. Queried Tempo traces,
  Prometheus counters, and Loki logs through authenticated Grafana, and
  verified seven provisioned dashboards. The first Loki query timed out
  during startup. The test now checks backend readiness and limits the
  query to the probe interval.
- PASS `make workflow-test` (2 tests in 38.24 s). Checked the actual
  Temporal outbox, runner launch, and gateway span links to the Control
  trace. Approval reasons and SQL text were absent in span attributes.
- PASS `make model-test` (4 tests in 7.53 s) and `make lint typecheck test`
  (64 non-Docker tests), including default deny with an unavailable
  collector. Active alerts and retention were configured for local use.

## AO-018

- PASS `make portal-e2e`. One Chromium journey passed in 4.3 s after the
  local services had started. It authenticated with real Keycloak,
  registered an agent, rejected invalid YAML, validated and published v1,
  and checked isolated registry views across two teams. The BFF session
  cookie was Secure and HTTP-only.
- PASS `make registry-test` (11 tests in 7.14 s), `make identity-test`
  (7 tests in 35.74 s), `make lint typecheck portal-build portal-contract-check`.
- The registry's package-age gate rejected two latest package versions.
  The lock uses earlier gate-compliant Lucide and Playwright releases.
  The gate configuration is unchanged.

## AO-019

- PASS `make e2e`. Three Chromium journeys passed in 30.5 s against local
  Keycloak, PostgreSQL, OPA, Temporal, and the fake gateway. Verified
  independent approval and dispatch, stale rejection, expiry, cancellation,
  and SSE resume using a nonzero Last-Event-ID. An auditor previewed live
  policy decisions. The operator saw committed audit events.
- PASS `make execution-test` (3 tests in 7.49 s), `make policy-test`
  (7 tests in 14.93 s), `make approval-test` (2 tests in 14.64 s), and
  `make lint typecheck portal-contract-check`.
- Early browser runs exposed an implicit label locator, offline stream
  handling, and redundant reads exhausting the real request quota. The
  revised browser client resumes the prior cursor and uses committed SSE
  frames to update state without redundant reads.

## AO-020

- PASS `make reference-test` (5 tests in 0.09 s) and `make test` (69
  non-Docker tests).
- PASS `make demo`. One Chromium journey passed in 20.3 s. It published
  five agents and ran all five positive synthetic scenarios, a forbidden
  resource, and rejected remediation. The verification found the committed
  audit event, the chosen execution trace in Tempo, and the fake remediation
  dispatch counter in Prometheus via Grafana.
- PASS `make gateway-test` (2 tests in 11.21 s), lint, and type checks.
  The initial negative demo exposed a telemetry name collision. The
  transaction rolled back and no tool dispatched. The fix restored the
  committed denial and structured model feedback.

## AO-021

- PASS `make security-regression`. 78 checks passed in 22.43 s. Covered
  stale policy and disabled agents, racing approval and cancellation,
  cross-team reads, audit failure rollback, schema-invalid tool output,
  and redaction of credential-like tool output.
- PASS `make db-test` (5 tests in 6.66 s), including clean upgrade,
  downgrade and reapply. PASS `make policy-test` (7 tests in 14.79 s).
- PASS `make lint typecheck security` and `git diff --check`. Gitleaks
  found no leaks and the Python and pnpm audits found no known vulnerabilities.

## AO-022

- PASS `make infra-check`. Recursive format checks and provider-locked
  validation passed for the bootstrap and staging roots. One bootstrap and
  eight staging mock plans passed. Cases assert object encryption, bucket
  access policy, tier placement, runner network restrictions, exact IAM
  bindings, image controls, and budget alerts. Negative plans rejected
  wildcard roles, unpinned task definitions, duplicate zones and a zero budget.
- PASS Trivy 0.77.0 embedded policy gate. Zero high or critical findings.
  An unfiltered scan reported one low finding (AWS-0089, state bucket
  access logging). The AO-025 audit review owns state access logging.
- An initial mock assertion treated a set as an indexable list. Corrected
  the assertion and reran both roots with the read-only signed locks.
- NOT RUN live S3 backend initialization, an AWS plan, an apply, policy
  simulation, resource provisioning, and effective AWS validation.

## Batch 02 final regression

Integration and browser tests used Docker Desktop ARM64, real local
PostgreSQL, Keycloak, OPA and Temporal, and fake model and tool providers.
Tests that exercise AWS SDK calls use strict request stubs.

| Command | Result |
|---|---|
| `make bootstrap lint typecheck` | PASS. Frozen dependency locks, Ruff, ESLint, Prettier, actionlint, mypy on 107 sources, and TypeScript. |
| `make test` | PASS. 69 passed, 37 deselected in 3.89 s. |
| `make compose-config` and `make integration` | PASS. 37 integration tests in 172.37 s, including disposable Compose startup, platform and network isolation, shutdown, restart and database persistence. |
| `make db-test identity-test registry-test tool-test policy-test` | PASS. 5, 7, 11, 10 and 7 checks respectively. |
| `make events-test execution-test runner-test model-test workflow-test` | PASS. 7, 3, 8, 4 and 2 checks respectively. |
| `make gateway-test approval-test dispatch-test aws-tool-test` | PASS. 2, 2, 2 and 9 checks respectively. |
| `make telemetry-test reference-test security-regression` | PASS. 3, 5 and 78 checks respectively. Security regression completed in 22.09 s. |
| `make portal-contract-check portal-build` | PASS. Generated API artifacts matched and Vite built the production bundle. |
| `make e2e` | PASS. Three Chromium tests in 30.1 s. Earlier attempts exposed a stale queue selection and the test browser's team-switch redirect. The test now follows the exact approval from the current execution. See `43204b1`. |
| `make demo` | PASS. One Chromium scenario in 21.0 s covered all five agents, a forbidden resource, approved and rejected remediation, and the committed audit, Tempo trace and Prometheus counter through Grafana. Disposable data was removed. |
| `make infra-check` | PASS. Two roots validated, nine mock plan cases passed, and zero high or critical Trivy findings. |
| `make security` | PASS. Gitleaks found no leaks in history and staged and unstaged changes. Python and pnpm dependency scans found no known vulnerabilities. |
| Hosted CI, native Linux, live model providers and AWS staging | NOT RUN. |
| Checkout-wide destructive reset | NOT RUN. The tests cleaned up only disposable fixtures. |

Starlette emits a TestClient deprecation warning for HTTPX. Targeted test
counts overlap with the unit and integration suites.

# Batch 03 test evidence

## AO-023

- PASS predecessor locked bootstrap, 37 integration tests in 153.88 s,
  eight runner checks in 7.38 s, and nine foundation mock plans.
- PASS migrated ECS terminal binding and STS request wire tests
  (two checks in 7.02 s). PASS `make db-test workflow-test` (5 and 2
  tests). Replay rejected a repeated challenge and the pre-bootstrap token.
- PASS `make lint typecheck test portal-contract-check`. 70 unit tests passed
  in 4.52 s. PASS `make infra-check` with 19 mock plans across three roots.
- PASS `make container-build` for 14 native Linux ARM64 image targets.
  PASS `make container-smoke` after correcting an initial readiness race
  in the HTTPS probe. Live Fargate startup, ingress and egress, TLS
  provisioning, and provider integration remain NOT RUN.

## AO-024

- PASS `actionlint .github/workflows/*.yml`, `make typecheck`,
  the staging input negative test, and `make infra-check` with 20 mocked
  plans. Plan policy has no write or secret retrieval authority. Deploy
  policy can only pass the migration execution role.
- FAIL initial `make container-scan`. 14 CycloneDX catalogs and 14 reports
  generated locally. 13 image targets exceeded the security gate. The
  Debian base reported CVE-2025-7458 and CVE-2023-45853 as critical.
- NOT RUN hosted workflows, remote publication, AWS plans and deployment.

## AO-025

- PASS `make recovery-test`. One test in 14.01 s using two separate
  disposable PostgreSQL projects. Backup took 0.120 s. Import and verification
  took 0.213 s after target readiness. Signed sequence 3 and the committed
  execution and outbox survived. No measured gap in these synthetic records.
- PASS `make infra-check`. 21 mock plans passed across all three roots.
  The audit plan checked separate signing and storage, Object Lock,
  multi-region CloudTrail, and a disabled-by-default private schedule.
- PASS lint and type check. NOT RUN real KMS, CloudTrail, SNS delivery,
  RDS restore or cloud recovery time.

## Container remediation

- POSIX packaging uses the same Python 3.12.16 on the pinned Debian
  Trixie base. Loki 3.7.11, Grafana 13.3.2 and Alertmanager 0.35.1 replace
  the earlier pinned supply-chain inputs. Major Tempo changes remain
  outside the compatible patch update.
- PASS 14 ARM64 builds and the read-only HTTPS portal and runner smoke.
- FAIL the re-scan gate. Trivy produced 14 reports and 14 CycloneDX SBOMs.
  Across 14 images there are zero critical and 411 high finding instances.
  The same library finding may appear in more than one image. OPA and
  Loki passed. The other 12 targets remain blocked for publication.

## AO-026

- PASS credential-free predecessor tests, provider wire checks, runner proof
  negatives, recovery rehearsal and Terraform mock plan validation.
- BLOCKED actual AWS staging due to release scans and lack of approved
  account, region, retention, budget, network decisions and explicit
  authorization. All live service checks are NOT RUN.

## AO-027

- PASS `make benchmark` execution and its configured HTTP and error
  thresholds. 50 k6 VUs for ten minutes, 16,365 requests, 26.98 req/s,
  Control API p95 63.55 ms, policy p95 10.22 ms. Strict 50 RUNNING goal
  failed at 42, with 50 in flight including queued. See [raw evidence
  locations and timing](../BENCHMARK.md).
- PASS API restart and database outage case after correcting a fixture
  issue. Docker reallocates an ephemeral PostgreSQL port after stop/start.
  The test now reconnects on the actual port and still asserts fail-closed
  outage behavior and a single preserved execution.
- PASS two Temporal recovery tests, two dispatch fault tests, and prior
  isolated restore evidence. AWS recovery and load remain NOT RUN.

## AO-028 final local commands

| Check | Observed result |
|---|---|
| `make bootstrap lint typecheck test compose-config portal-contract-check docs-check` | PASS. Locked Python and frontend bootstrap, lint, mypy, TypeScript, generated API schema, and local Compose configuration. The final standalone unit rerun passed 71 tests in 4.21 s. |
| `make coverage` | PASS. 113 Python tests (71 unit and 42 integration) passed in 194.64 s. Core line coverage was 83.02% over 3,810 statements, above the 80% threshold. Machine-readable report at `.local/release/coverage.json`. |
| Clean staged-tree archive, `make bootstrap up down up`, reset guard | PASS. No pre-existing virtual environment or node modules. A synthetic committed row survived normal shutdown and startup. Reset without confirmation was rejected, and confirmed cleanup affected only the isolated checkout. |
| `make e2e` and `AGENTOPS_CAPTURE_DEMO=1 make demo` | PASS. Three Chromium journeys in 31.1 s. The final captured five-agent journey passed in 21.6 s and verified audit, trace and Prometheus evidence. Two genuine screenshots and separate operator and approver recordings are in `.local/release/demo/`. Verified that both WebM videos contain VP9 streams (22.2 s operator and 19.4 s approver). |
| `make portal-build`, `make portal-contract-check`, `make docs-check` | PASS. The Vite bundle built, the generated OpenAPI and TypeScript matched, and the repository link check covered 58 Markdown documents. |
| `make demo-serve` with a generated Grafana password | PASS. The HTTPS application health check and authenticated Grafana health check responded on loopback. A terminal-style interrupt removed the disposable networks and PostgreSQL volume. |
| `make resilience-test` | PASS. Seven checks in 71.70 s, including API and database outage, worker replay, uncertain dispatch, runner deadline and gateway transport timeout. The runner retried with a fresh capability, the interrupted capability was revoked and zero tool invocations were created for the stalled gateway scenario. |
| `make recovery-test` | PASS. One isolated restore test in 13.91 s. Backup 0.125 s, import and verification 0.250 s after target readiness, signed sequence 3 and no synthetic committed record gap. |
| `make security security-regression` | PASS. No secret leaks or known locked Python or pnpm vulnerabilities. 80 security checks in 26.28 s. |
| `make infra-check` | PASS. Formatting, three root validations, 21 mock plans and the default-root configuration gate. |
| `make infra-security-modules` | FAIL. Standalone scanning exposed AWS-0053 and AWS-0132 for the intended HTTPS ALB and ALB log bucket. Both are unsuppressed and require review. |
| `make container-build container-smoke` | PASS. 14 Linux ARM64 image targets and a read-only HTTPS portal and runner smoke. |
| `make container-scan` | FAIL. Zero critical and 411 high finding instances. 14 vulnerability reports and 14 SBOMs. |
| `docker build --platform linux/amd64 --target runner` and read-only runner import | PASS. Emulated x86_64, UID 10001, network disabled. |
| Hosted CI, independent security review, live AWS plan/apply, real providers, cloud IAM and cloud load/restore | NOT RUN. |

The first full final pytest attempt had 111 passes and one restart-fixture
failure. The restart test now discovers the reallocated PostgreSQL port
before reconnecting. The targeted recovery and full coverage reruns passed.
The first interactive shutdown received two terminal interrupts while
cleaning up. The subsequent run handled both signals and completed cleanup.
Pytest reported one Starlette TestClient deprecation warning.
