# Local load and recovery benchmark

## Method

Run `make benchmark` with the pinned stack and k6 2.1.0. The default
creates 50 virtual users, each with a distinct synthetic operator, scoped
team, environment and published agent version. It keeps users active for
ten minutes. Each iteration submits an execution that proposes an allowed
inventory read and polls the outcome every two seconds. The application
uses real local PostgreSQL, OPA, Temporal and the fixed subprocess
runner. Model and infrastructure actions stay synthetic.

The HTTP load harness binds a disposable IPv4 loopback origin. It supplies
time-limited synthetic sessions, uses server-side membership and CSRF
checks, and measures the application path without browser TLS overhead.
Real Keycloak and HTTPS are exercised separately by the browser suite.
The worker retains its configured concurrency of five activities. The
benchmark records RUNNING and queued-plus-running counts separately.
Component timing records only span names and durations. Database sampling
uses 250 ms intervals and Docker resource sampling uses 30 s intervals.

The steady-state gate compares HTTP p95 to 300 ms, policy decision p95
to 50 ms, observed running concurrency to 50, and execution failures to
a separately instrumented 1% k6 threshold. The first agreement check
times approval through terminal success. It runs once before the load
window. Approval latency is a single sample. A separate cold-policy percentile
remains pending.

Raw artifacts remain local under `.local/benchmark-batch03/` for the
reported run. They include k6 request metrics and summary, component
latencies, workflow queue timing and resource samples.

## Observed environment

Apple M4, 10 CPU cores, 16 GiB host memory and macOS 27.2.1 ARM64.
Docker Desktop's Linux ARM64 VM reported 10 CPUs and 8,319,504,384
bytes of memory. PostgreSQL 17.12 had a 512 MiB container limit,
Temporal 1.32.2 had 1 GiB, and OPA 1.23.0 had 256 MiB. The harness
used k6 2.1.0 and the repository's locked Python 3.12 runtime.

## Observed workload and results

One ten-minute run with 50 virtual users completed. k6 recorded 16,365
HTTP requests at 26.98 requests per second. Seven submission requests
returned HTTP 429 (0.043% of requests). It recorded 3,112 iterations, including 3,104 observed
successful completions and eight unsuccessful client observations
(0.257%). The database had 3,106 terminal successes including the
pre-load approval sample. The counts represent different observation
points, including the final drain.

| SRS or experimental criterion | Measurement | Status |
|---|---:|---|
| Control API p95 below 300 ms | 63.55 ms | PASS |
| Local policy p95 below 50 ms | 10.22 ms | PASS |
| 50 simultaneously outstanding controlled runs | 50 queued or running | PASS |
| 50 simultaneously RUNNING executions | Peak 42 | FAIL |
| k6 execution failure rate below 1% | 0.257% | PASS |
| Cloud startup, capacity, recovery and SLO under load | — | NOT RUN |

| Measurement | Samples | p50 | p95 | p99 |
|---|---:|---:|---:|---:|
| Control API HTTP | 16,365 | 26.71 ms | 63.55 ms | 122.12 ms |
| PostgreSQL queries | 507,192 | 0.86 ms | 6.54 ms | 12.88 ms |
| OPA evaluation | 6,212 | 5.85 ms | 10.22 ms | 13.25 ms |
| Gateway HTTP | 24,850 | 28.07 ms | 60.66 ms | 81.06 ms |
| Fake model adapter | 6,212 | 0.048 ms | 0.104 ms | 0.139 ms |
| Temporal outbox delivery | 3,107 | 7.50 ms | 13.00 ms | 19.11 ms |
| Workflow scheduling delay | 3,106 | 486.92 ms | 4,940.42 ms | 5,618.49 ms |
| Fixed runner activity | 6,212 | 346.58 ms | 424.75 ms | 494.01 ms |
| Observed execution completion | 3,104 | 8,167 ms | 16,278 ms | 20,196.72 ms |

One approval sample reached terminal success 640.27 ms after review
started. The largest sampled CPU values were PostgreSQL 125.57%,
Temporal 80.85%, and OPA 4.70%, on Docker's per-core scale. Sampled
memory peaks were 338.4 MiB, 325.4 MiB, and 28.21 MiB respectively.

The measured queue delay and turn activity time account for a substantial
part of the completion tail. The fixed five-activity worker and the
one-turn isolation boundary stayed in place. Cloud runner startup,
cold-policy percentile, capacity tuning and sustained SLO checks need
separate measurement.

## Recovery

The AO-025 isolated restore preserved the committed audit, execution and
outbox records. Backup took 0.120 s and import plus verification took
0.213 s after the disposable target was ready. These measurements exclude
AWS provisioning, snapshot initialization and any production data gap.
[Recovery evidence](progress/TEST_EVIDENCE.md#ao-025)
