# AO-001 foundation review

The project owner conditionally accepted AO-001 on 2026-12-01 based on the
reported local checks and approved ADR-008 through ADR-019. ADR-013 remains
subject to performance validation. Hosted CI and pull request validation are
pending because there is no GitHub remote. [Decision index](DECISIONS.md)

## Approved architecture and boundaries

- AgentOps serves one organization with multiple teams. Users register agents through a
  portal or versioned declarative YAML. Supported real model families are
  OpenAI-compatible and Bedrock. The approved direction uses a controlled
  runtime, ECS Fargate for AWS isolation, Compose for local development, a
  dedicated AWS staging sandbox, and Apache-2.0 licensing.
- The baseline lays out the portal, control API, workflow worker, isolated runner
  and tool gateway. The model proxy is an internal gateway route. PostgreSQL holds
  business state and Temporal drives orchestration through a transactional
  outbox. OPA evaluates server-constructed requests. Components use private
  authenticated interfaces and export redacted telemetry through OpenTelemetry.
- Server-verified memberships and roles scope every operation, including lists and
  SSE. Model output and tool output are untrusted. The runner cannot access the
  database, Temporal, STS or tool dispatch. The gateway independently validates
  requests and uses only fixed adapters and preconfigured scoped roles. The
  platform disallows uploaded code, arbitrary endpoints and model-supplied IAM
  authority. Missing, stale or unavailable policy denies the request.
- An independent approver authorizes the exact invocation digest with a policy
  revision and expiry. Dispatch revalidates and consumes approval atomically in
  the database. Uncertain external writes enter reconciliation. Redacted
  operational telemetry is separate from the required transactional audit trail.

## Foundation dependencies and scope

AO-001 has no predecessor. It establishes the approved directory layout using
placeholder files for future components. uv pins the Python environment and
locks Ruff and mypy for static checks, pytest for foundation regression tests,
and pip-audit for Python advisory checks. pnpm locks ESLint, Prettier and
TypeScript for portal workspace checks. The workspace has no runtime packages.
The CI workflow also pins actionlint for workflow validation and Gitleaks for
secret detection. The image lock records the verified Python and Node base
image indexes for review before container builds are introduced. Service images
belong with the Compose baseline.

The fake-mode example declares only synthetic providers and disables AWS
instance metadata. The validator rejects real providers, extra settings,
duplicates, missing settings and symlinked config. No services, migrations or
executable API and manifest contracts are introduced.

## Local closure evidence

`make bootstrap`, `make lint`, `make typecheck`, and `make test` passed on
macOS ARM64 with the locked toolchain. All 13 foundation tests passed.
`make security` found zero secrets and reported zero known Python or pnpm
dependency vulnerabilities. `git check-ignore` confirmed that local dotenv
files, credentials, generated outputs, and local runtime data are excluded.
The fake-mode example is tracked.

## Items for human decision

- Select the staging IdP in AO-004/AO-024. Select and prove the isolation of
  the per-turn capability bootstrap in AO-010 before staging. Resolve the
  proposed AWS region, Bedrock model access and quotas, retention, audit
  archive and Object Lock options, and recovery targets with the responsible
  tickets and environment owners.
- Resolve the Temporal workflow ID wording before AO-012. The system
  architecture gives `execution:<uuid>`, while the runtime specification says
  the workflow ID is the execution UUID. No workflow ID is implemented here.

The project owner authorized AO-002, which supplies PostgreSQL, Temporal,
Keycloak and OPA via Compose. AO-003 owns the first migrations and AO-005 owns the
manifest schema. AO-022 also depends on AO-001 and follows the separate
infrastructure review path.
