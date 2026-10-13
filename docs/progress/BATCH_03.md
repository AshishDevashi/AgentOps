# Batch 03 production and release preparation

Scope is AO-023 through AO-028. Base is `2106386` on the Batch 02 branch.
Batch 03 allows local implementation and verification. AWS access, hosted
deployment, paid providers and publication require separate authorization.

Predecessor evidence includes the Batch 01 and 02 records, owner acceptance
of AO-001 and AO-002, and a fresh Batch 02 rerun. Locked bootstrap succeeded,
37 integration tests passed in 153.88 seconds, eight runner tests passed in
7.38 seconds, and all nine Terraform mock plans passed. Live IAM, AWS
network routing and cloud prices remain unverified.

## AO-023

Added private workload and production-reference modules, KMS-encrypted RDS
and application logs, ACM ingress, digest-pinned task definitions, per-task
execution roles, and fixed ECS runner placement. Migration 0016 consumes a
verified runner task binding once. Local subprocess behavior remains intact.
Cloud service activation stays explicit. All 14 local ARM64 images built.
The HTTPS portal smoke and isolated non-root runner import passed.
Configured staging and production-reference mock plans passed.

## AO-024

The protected hosted pipeline uses distinct OIDC plan and deploy subjects.
Credential-free workflow validation and the role separation mock plan passed.
The first image scan generated 14 SBOMs and failed the high/critical gate
on 13 images. Publishing remains blocked. The findings are retained for
remediation and release review.

## AO-025

The separate archive login exports only verified bounded audit chunks.
Independent signature checks reject modified content and different keys.
The isolated PostgreSQL restore preserved migration, execution, outbox
and audit state. Mocked plans exercised KMS separation, CloudTrail
validation, retention and the private archive task. AWS delivery remains
unverified.

## AO-026

The staging guide lists explicit authorization, cost, role, region and
provider decisions and the evidence needed for the sandbox exercise.
Real AWS staging acceptance is blocked. The base image correction
eliminated detected critical findings and left high findings in 12
images. Preserved the gate and continued authorized local tests.

## AO-027

The ten-minute k6 test used 50 distinct users and real local services.
It achieved 50 in-flight executions, 42 simultaneously RUNNING,
63.55 ms Control API p95, and 10.22 ms policy p95. The strict
50 RUNNING target remains unmet. The recovered database retained API
sessions and the one committed execution after Control API restart.
AWS capacity and recovery remain unverified.

## AO-028

Prepared `1.0.0-rc.1` with the developer and examiner guides, release
evidence, academic report, diagrams, presentation, viva and disclosure.
The clean archived checkout installed from locks, preserved a committed
record across shutdown and startup, and enforced reset confirmation.
The final Python suite passed 113 tests with 83.02% core line coverage.
Browser acceptance, the five-agent demo and the signed audit restore
passed. Image and infrastructure security findings remain release gates.
See the [final verification record](TEST_EVIDENCE.md#ao-028-final-local-commands)
and [release criteria](FINAL_RELEASE_STATUS.md).

| Ticket | Local commit |
|---|---|
| AO-023 | `583edc2` workloads, `b5646bf` image remediation |
| AO-024 | `ae96ac4` federated delivery |
| AO-025 | `fa8eb3b` archive and restore |
| AO-026 | `f6423d0` staging authorization package |
| AO-027 | `01d5a8a` load and recovery |
| AO-028 | `docs(AO-028): prepare the local release candidate and evidence` |
