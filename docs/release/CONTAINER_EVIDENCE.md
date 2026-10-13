# Release image evidence

The final ARM64 run built all fourteen OCI targets and ran the read-only
non-root smoke. The release gate scanned the local Docker images and
generated a CycloneDX SBOM for each. The shared base uses Python 3.12.16 on
Debian Trixie. Earlier critical findings disappeared in the rebuilt scan.
The gate still fails on the remaining high findings.

| Image | High | Critical | Gate |
|---|---:|---:|---|
| alertmanager | 2 | 0 | FAIL |
| collector | 54 | 0 | FAIL |
| control-api | 55 | 0 | FAIL |
| grafana | 18 | 0 | FAIL |
| loki | 0 | 0 | PASS |
| migration | 55 | 0 | FAIL |
| opa | 0 | 0 | PASS |
| prometheus | 2 | 0 | FAIL |
| runner | 55 | 0 | FAIL |
| tempo | 2 | 0 | FAIL |
| temporal | 3 | 0 | FAIL |
| tool-gateway | 55 | 0 | FAIL |
| web-portal | 55 | 0 | FAIL |
| workflow-worker | 55 | 0 | FAIL |

Trivy wrote the local vulnerability and SBOM JSON under
`.local/release/images-final/`. Totals count occurrences per image and
may repeat common libraries. The reports contain 24 distinct high-severity
advisory IDs. Trivy lists a fixed version for 40 of the 411 high findings.
The other 371 entries are Debian packages with no fixed version listed in
this scan. The fixed-version entries span Debian, Alpine, Rust and Go
dependencies. Embedded dependencies require a verified upstream image
or a reproducible rebuild with the updated dependency. Use `make container-build container-smoke
container-scan` to reproduce. The emulated Linux AMD64 check built and
imported the non-root runner with its network disabled. Hosted CI and
native Linux hardware remain pending.

See the [security assessment](../security/FINAL_ASSESSMENT.md) for release
impact and the [test evidence](../progress/TEST_EVIDENCE.md) for other gates.
