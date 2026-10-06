# AgentOps — implementation specification pack
Approved architectural direction and detailed design baseline v1.0 (2026-12-01).

## Start here
1. Read AGENTS.md and docs/PRODUCT_REQUIREMENTS.md.
2. Read SYSTEM_ARCHITECTURE, THREAT_MODEL and the ADRs.
3. Read the relevant contracts and specifications for the first backlog ticket.
4. Implement the next approved backlog ticket, verify its acceptance criteria, and submit it for review.

## Document map
- docs/PRODUCT_REQUIREMENTS.md and SRS.md: scope and requirements.
- docs/SYSTEM_ARCHITECTURE.md, DOMAIN_MODELS.md, DATABASE_SCHEMA.md, API_CONTRACTS.md: architectural and interface baseline.
- docs/specifications/: runtime, identity, gateway, policies, approvals, telemetry, UI, cloud and engineering rules.
- contracts/: declarative manifests, interface specifications, OpenAPI, and JSON Schema.
- docs/adr/: approved decisions and proposed defaults.
- docs/IMPLEMENTATION_BACKLOG.md: dependency-ordered work.
- docs/TESTING_STRATEGY.md and DEFINITION_OF_DONE.md: release gates.
- docs/runbooks/: operational procedures.
- docs/academic/: evaluation, report and demo.

Priority: security invariants > contracts > backlog > examples. Raise contradictions in an ADR before implementation. All non-approved choices are proposed defaults subject to review. Use a dedicated AWS sandbox; no production account or real customer data. The project is licensed under Apache-2.0.

## Foundation checks

Use Git, Make, the Node and uv versions in `.node-version` and `.uv-version`,
and the pnpm version in `package.json`. Make uses uv to locate or install the
exact Python version in `.python-version`. For the same tooling as CI, put
actionlint 1.7.12 and Gitleaks 8.30.1 on `PATH`. First-time installs and
dependency advisory checks need access to the public package registries.

```sh
make bootstrap
make lint
make typecheck
make test
make security
```

Optionally copy `.env.example` to `.env` to prepare local configuration. The
foundation checks accept only the local environment, fake model and tool
providers, and disabled AWS instance metadata. They read the file as data.
Keep local configuration and credentials outside version control.

`make security` scans Git history and staged and tracked worktree changes with
redaction, then audits the Python and pnpm dependency sets against published
advisories. Stage intended source files before running the secret check so it
includes new files. See the workflow for tool download pins and the same checks
on pull requests.

See [the foundation review](docs/adr/AO-001_REVIEW.md)
for open decisions and [the license](LICENSE) for the terms of use.

## Local Compose

Use a local Docker Engine and the Docker Compose plugin. Run the foundation
bootstrap first, then start the fake-mode infrastructure.

```sh
make compose-config
make up
make status
make logs
make integration
make down
```

Keycloak OIDC discovery is available at
`http://127.0.0.1:8080/realms/agentops-local/.well-known/openid-configuration`.
Set `AGENTOPS_KEYCLOAK_PORT` to a different local port if 8080 is occupied.
PostgreSQL, Temporal, OPA, and Keycloak management have no published host ports.
The stack uses synthetic database credentials and requires no AWS or model API keys.

`make down` preserves database data. To erase the local Compose database
volume for this checkout, run `make reset-demo CONFIRM_LOCAL_RESET=1`.
The smoke suite runs in its own temporary Compose project and cleans up the
synthetic data it creates. See the [local operations runbook](docs/runbooks/OPERATIONS.md#local-setup)
for readiness, command behavior, and troubleshooting.

Batch 01 adds the local Control API, private gateway, and Temporal worker.
Follow the [core platform runbook](docs/runbooks/OPERATIONS.md#run-the-local-core-platform)
for loopback configuration, migrations, and startup. Verification results
are recorded in [batch test evidence](docs/progress/TEST_EVIDENCE.md).

## Local demonstration

With Docker running and the foundation tools installed, run:

```sh
make bootstrap
pnpm --filter @agentops/web-portal exec playwright install chromium
make demo
```

The demo starts disposable loopback services, registers and runs five
synthetic agents, and verifies approval, denial, audit, trace, and metric
evidence. See the [operations runbook](docs/runbooks/OPERATIONS.md#reference-demonstration)
for reproduction details. To use the portal interactively, follow the
[local portal setup](docs/runbooks/OPERATIONS.md#local-portal).

## Terraform foundation

`make infra-check` checks formatting, security configuration, and mock plans
for the sandbox state and network roots. It uses Terraform 1.14.8, locked
AWS provider 6.74.0, and Trivy 0.77.0. See the
[Terraform foundation runbook](infrastructure/terraform/README.md) for
the state layout, endpoint boundaries, and staging review gates.
