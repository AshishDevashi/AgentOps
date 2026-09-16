# AO-002 Compose baseline review

Verified locally on 2026-12-01 on macOS ARM64 using Docker Desktop with Engine
29.8.2 and Compose 5.6.0. Human review, hosted CI, and pull request validation
are pending.

## Infrastructure

| Image | Version | Service interface |
|---|---|---|
| PostgreSQL | 17.12-bookworm | `postgres:5432` on the internal network |
| Temporal server | 1.32.2 | `temporal:7233` on the internal network |
| Temporal admin tools | 1.32.2 | One-shot schema initialization and short-lived CLI checks |
| Keycloak | 26.8.2 | HTTP on `127.0.0.1:8080` by default. Management port 9000 is unpublished. |
| OPA | 1.23.0-static | `opa:8181` on the internal network |

The registry indexes for all five images advertise Linux ARM64 and AMD64.
Compose pins the verified SHA-256 index digests. Keycloak alone joins a
second bridge for loopback access. PostgreSQL stores service data in one
checkout-scoped volume, with distinct databases and logins for Keycloak and
Temporal. The `agentops` database is reserved for AO-003. [Compose configuration](../../compose.yaml)

The stack uses synthetic credentials and fake mode. Compose drops Linux
capabilities, enables no-new-privileges, and uses read-only filesystems
where the images support them without a custom build. The OPA policy
returns a denial for every input. A reset requires an explicit confirmation
and a Unix Docker socket. [Local operations runbook](../runbooks/OPERATIONS.md#local-setup)

## Local acceptance evidence

| Criterion | Result | Evidence |
|---|---|---|
| Compose configuration validates | PASS | `make compose-config` and structured configuration assertions |
| Clean startup | PASS | Freshly named Compose project and volume |
| Services healthy | PASS | Docker health for all four long-running services and exit 0 for the schema job |
| PostgreSQL accepts connections | PASS | Authenticated TCP queries to all four databases. Cross-service logins denied. |
| Temporal operational | PASS | gRPC health, namespace creation, and namespace readback |
| Keycloak discovery | PASS | Host request on a loopback port and issuer and JWKS assertions |
| OPA health and policy evaluation | PASS | HTTP health and decisions through the internal interface |
| Default deny | PASS | Empty input and an input claiming administrative authority and permission both denied |
| PostgreSQL data persists | PASS | A row inserted before `down` survives the next `up` |
| Reset blocked without confirmation | PASS | Negative tests reject absent or invalid confirmation and a remote Docker endpoint |
| Provider credentials unnecessary | PASS | Smoke environment removes AWS and model-provider variables. No provider endpoints are configured. |
| AO-001 regressions | PASS | `make bootstrap lint typecheck test security`, with 14 non-Docker tests on the AO-002 branch |

| Command | Result |
|---|---|
| `DOCKER_DEFAULT_PLATFORM=linux/arm64 make integration` | 7 passed in 79.67 seconds on macOS ARM64 Docker Desktop |
| `DOCKER_DEFAULT_PLATFORM=linux/amd64 make integration` | 7 passed in 190.06 seconds under AMD64 emulation on the same host |
| Native Linux AMD64 host and hosted GitHub Actions | NOT RUN |

The suite checked the manifest selected for each running container. The
development runs exposed a Keycloak realm import filename mismatch, a
missing host port on an internal-only Docker network, and architecture checks
that read the host variant of a multi-platform index. The final runs include
the corrected realm import, loopback bridge, explicit platform selection,
and selected-manifest checks. [Smoke test source](../../tests/integration/test_local_stack.py)

A disposable checkout also passed `make up`, `make status`, `make logs`, and
`make down`. An unconfirmed `make reset-demo` failed and preserved the volume.
`make down` also preserved it. `make reset-demo CONFIRM_LOCAL_RESET=1` then
removed only the disposable checkout's volume.

`sh -n` and `bash -n` passed for the Temporal and Keycloak scripts. The pinned
OPA `fmt --fail` check passed. Gitleaks found no secrets. Python and pnpm
advisory scans reported no known vulnerabilities.

AO-003 can use the locally verified PostgreSQL baseline once AO-002 has been
reviewed and approved. The application database and migration directory are
ready for that ticket.
