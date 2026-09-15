# AgentOps — implementation specification pack
Approved architectural direction and detailed design baseline v1.0 (2026-12-01).

## Start here
1. Read AGENTS.md and docs/PRODUCT_REQUIREMENTS.md.
2. Read SYSTEM_ARCHITECTURE, THREAT_MODEL and the ADRs.
3. Read the relevant contracts and specifications for the first backlog ticket.
4. Implement AO-001 only, verify its acceptance criteria, and submit a review. Do not generate the whole platform in one pass.

## Document map
- docs/PRODUCT_REQUIREMENTS.md and SRS.md: scope and requirements.
- docs/SYSTEM_ARCHITECTURE.md, DOMAIN_MODELS.md, DATABASE_SCHEMA.md, API_CONTRACTS.md: architectural and interface baseline.
- docs/specifications/: runtime, identity, gateway, policies, approvals, telemetry, UI, cloud and engineering rules.
- contracts/: illustrative declarative manifests and normative interface details in Markdown. Executable OpenAPI, JSON Schema and migrations are implementation deliverables, not present yet.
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

`make up`, `make down` and `make integration` are reserved for the AO-002
Compose baseline. The browser and demo targets report their prerequisite
tickets until those features exist. `make reset-demo` already requires
`CONFIRM_LOCAL_RESET=1`. Synthetic demo data arrives in AO-020.
See [the foundation review](docs/adr/AO-001_REVIEW.md)
for open decisions and [the license](LICENSE) for the terms of use.
