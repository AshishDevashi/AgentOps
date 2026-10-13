# Operational runbooks
## Local setup
Follow the [foundation checks](../../README.md#quick-start) to install the
locked toolchain and run the current checks. Copy `.env.example` to `.env` to
prepare local fake mode if you need a local configuration file.

Use a local Linux Docker Engine or Docker Desktop with Compose. The commands
select a Compose project scoped to the absolute checkout path and require a Unix
Docker socket. Use the same checkout to stop and restart a stack with its
existing volume.

| Command | Behavior |
|---|---|
| `make compose-config` | Renders and validates Compose configuration without starting containers. |
| `make up` | Validates fake-mode configuration, starts the services, waits up to four minutes for Compose readiness, then checks Temporal gRPC and Keycloak loopback discovery with bounded timeouts. Initial image pulls can add time. |
| `make status` | Lists service status, health, and the exit status of the Temporal schema setup job. Exit 0 for that job is expected. |
| `make logs` | Prints the last 100 log lines per service. |
| `make down` | Stops and removes the project's containers and network while preserving the PostgreSQL named volume. |
| `make reset-demo CONFIRM_LOCAL_RESET=1` | Removes the checkout's local stack and its database volume. Includes all local PostgreSQL data, Temporal history, and Keycloak state. Requires explicit confirmation and a Unix Docker socket. |
| `make integration` | Uses a uniquely named disposable project and an ephemeral loopback port. Checks readiness, service isolation, policy, and persistence, then removes the test project and its volume. |

On an engine with support for the requested architecture, set
`DOCKER_DEFAULT_PLATFORM=linux/arm64` or `DOCKER_DEFAULT_PLATFORM=linux/amd64`
when invoking `make integration` to verify that image variant explicitly.

PostgreSQL 17.12 serves separate `agentops`, `temporal`,
`temporal_visibility`, and `keycloak` databases. Keycloak and Temporal use
separate non-superuser roles. Install the AgentOps roles and migrations before serving traffic.
PostgreSQL initializes roles and databases on first startup. The pinned
Temporal 1.32.2 admin tools initialize and update only the Temporal schemas
before the server starts.

Keycloak 26.8.2 serves the imported `agentops-local` realm at
`http://127.0.0.1:8080/realms/agentops-local` by default. Keycloak alone joins
the bridge used for the loopback binding. The management health endpoint is
unpublished. The bootstrap administrator in the Compose file is
for disposable local data. Keycloak imports missing realms on startup and
preserves an existing realm on restart.

OPA 1.23.0 listens on the internal network and loads the read-only bootstrap
policy at `data.agentops.authz.decision`. Every input receives a denial until
the policy engine ticket introduces reviewed authorization rules.

If startup fails, check `make status` and `make logs`. Check the Temporal schema
job for SQL errors, and confirm that Keycloak's loopback port is available.
Re-run `make up` after correcting the issue. Reserve reset for intentionally
discarding synthetic state.

### Application migrations

Run `database/roles.sql` as the provisioning administrator in the
`agentops` database, then provision credentials through the environment's
secret store for the separate logins. Supply a psycopg SQLAlchemy URL in
`AGENTOPS_MIGRATION_DSN` for the `agentops_migration` login and run
`make db-upgrade`. The normal runtime logins cannot run migrations.

`make db-test` creates a disposable PostgreSQL instance using Compose, with
a loopback-only test port and synthetic login credentials. It runs the
migration round trip and isolation suite, then removes its data volume.
Rehearse destructive downgrades in an isolated restore.

### Local browser identity

The local realm imports the `agentops-bff` PKCE client and synthetic operator
and approver profiles on a fresh Keycloak database. Existing realms are
preserved. For a retained realm, import the revised client and profiles
through Keycloak administration before using the new endpoints.

Set `AGENTOPS_OIDC_ISSUER` to the loopback realm issuer and run
`make db-seed-identity` with the migration DSN to seed database memberships.
The Control API uses `AGENTOPS_CONTROL_DSN`, `AGENTOPS_OIDC_CLIENT_ID`,
`AGENTOPS_WEB_ORIGIN`, and `AGENTOPS_BFF_SIGNING_KEY`. Supply a cryptographically
random key of at least 32 bytes as hex through the environment. For the checked-in
local client, use `https://127.0.0.1:8090` as the origin and configure
`AGENTOPS_TLS_CERT` and `AGENTOPS_TLS_KEY` for `make api`. Run
`make identity-test` for the disposable Keycloak and PostgreSQL integration.

Configure `AGENTOPS_AUDIT_READER_DSN` using the dedicated audit-reader login
to enable authorized audit reads. Mutations append audit records using the
same transaction as business state. Run `make events-test` to rehearse
rollback, duplicate delivery, and tamper detection in a disposable database.

### Run the local core platform

Start the Compose stack with the explicit development overlay when running
the application processes on the host.

```sh
AGENTOPS_DEV_ENDPOINTS=1 AGENTOPS_POSTGRES_PORT=15432 \
  AGENTOPS_OPA_PORT=18181 AGENTOPS_TEMPORAL_PORT=17233 make up
```

The overlay publishes those three ports on IPv4 loopback. The default
`make up` keeps those services unpublished. Provision the database roles,
apply migrations, and seed the local realm memberships using the commands
above. Trusted local database provisioning supplies an enabled synthetic
environment and team identity profile. Grant only the tool versions needed
by that profile. Keep real credentials out of the local stack.

Run these targets in separate local terminals with environment-specific
configuration from the operator's secret store.

| Target | Configuration |
|---|---|
| `make api` | Control and audit-reader DSNs, OIDC issuer and client, HTTPS web origin, BFF signing key, and local TLS files. Set `AGENTOPS_OPA_ORIGIN=http://127.0.0.1:18181`. |
| `make gateway` | `AGENTOPS_GATEWAY_DSN` with the gateway login, `AGENTOPS_GATEWAY_MODE=local-fake`, `AGENTOPS_OPA_ORIGIN=http://127.0.0.1:18181`, and the deployment keys below. The private API listens on `127.0.0.1:8091`. |
| `make worker` | `AGENTOPS_WORKER_DSN`, `AGENTOPS_GATEWAY_ORIGIN=http://127.0.0.1:8091`, `AGENTOPS_TEMPORAL_ADDRESS=127.0.0.1:17233`, and the worker proof key. Namespace and task queue default to `agentops-local`. |

Supply independently generated 32-byte hex values for
`AGENTOPS_WORKER_PROOF_KEY` and `AGENTOPS_TOOL_ARGUMENT_KEY`. The worker and
gateway share the former. Supply the latter to the gateway only and retain
it while its encrypted invocation records are needed. Keep both outside
source control.

Sign in at the API's `/api/v1/auth/login` route. An administrator creates
and activates a policy, a developer publishes a manifest using the approved
profile and tools, and an operator submits an execution. The API's
`/openapi.json` describes the implemented HTTP routes. Gateway tool proposals
produce authorization decisions. Dispatch depends on AO-014 and AO-015.

Run `make workflow-test` to exercise the durable loop, real Temporal worker
process recovery, tool bounds, and cancellation with disposable services.

## Staging deploy
Confirm account/region, quota, model access, budget and sandbox tags. Bootstrap remote state; run fmt/validate/plan, review IAM/network/cost, manual apply via approved environment; run migrations then smoke tests. Deploy digest, verify readiness, audit and traces. Roll back app to prior compatible digest; DB restore or forward fix, never blindly downgrade migrations. Destroy staging after approval and check residual charges.
## Incident response
Disable affected agent/profile, revoke runner sessions, stop new dispatch, cancel active runs, preserve audit/CloudTrail, rotate secrets if exposure suspected. Do not delete evidence. Identify execution and trace, inspect gateway/OPA and AWS request IDs. UNKNOWN write: freeze invocation, check CloudTrail/resource state, document independent reconciliation; no automatic replay. OPA outage: keep writes blocked, restore pinned bundle, verify deny tests before resuming. DB outage: reject dispatch, restore from backup if needed, reconcile outbox and Temporal state before resuming. Provider outage: pause new runs, enforce budget and retry bounds. Backup restore quarterly proposed: restore isolated DB, validate counts/checkpoints, measure RPO/RTO; never restore over live DB without plan.

## Local observability

Set a synthetic `AGENTOPS_GRAFANA_PASSWORD` in the local environment and
run `make telemetry-up`. Enable export in the Control API, worker, and
gateway terminals with `AGENTOPS_OTLP_ORIGIN=http://127.0.0.1:14318`.
The fixed runner inherits the collector origin and trace parent. Open
Grafana at `http://127.0.0.1:3000` and sign in as `local-observer`.
Keep that password available when running `make telemetry-down`.
`make telemetry-test` exercises all three export pipelines with
disposable services on ephemeral loopback ports.

## Local portal

Run `make portal-build` from the repository root, then start the API with
the TLS and OIDC configuration above. Open the API origin in the browser.
The portal fetches the API through the same origin. For browser acceptance
checks, install the pinned Chromium runtime with
`pnpm --filter @agentops/web-portal exec playwright install chromium`,
then run `make e2e`.

## Reference demonstration

After `make bootstrap` and the pinned Chromium installation, run
`make demo`. It starts disposable loopback services, uses the checked-in
synthetic operator and approver, and publishes the five reference
manifests through the Control API. It verifies authorized reads, a
forbidden resource, an independently approved synthetic remediation, a
rejected remediation, the audit event, and the corresponding trace and
metric. The disposable fixtures and dashboard data are removed afterward.

## Diagnostic procedures

| Symptom | Operator action |
|---|---|
| Startup or health check fails | Verify configured fake mode, pinned image versions, loopback ports and Compose health. Read `make logs`. Check `/livez` for the portal and `/readyz` for the Control API. |
| Execution is queued or stuck | Correlate its timeline, worker log and trace. Check Temporal and outbox lag. Preserve the journal and restart a failed worker once the dependency is healthy. |
| Pending approval | Confirm the digest, policy epoch, expiry and independent reviewer. Rejected or expired approvals require a new execution. |
| Policy dependency is unavailable | Keep operations blocked. Restore the reviewed evaluator and rerun the deny matrix. Check the active policy version and refresh the execution if it is stale. |
| Database unavailable | Reject mutations and new dispatch. Recover the connection or perform an isolated restore. Verify the audit chain and reconcile committed state with Temporal before resuming. |
| Uncertain tool write | Freeze the invocation and inspect provider receipts or CloudTrail under the approved reader role. Record the independent reconciliation decision. |
| Suspected credential exposure | Revoke affected workload roles or sessions, retain evidence, rotate through the secret system, and verify listener and task restarts. Use new workload trust material only after confirming trust anchors. |

Use the [staging runbook](AWS_STAGING.md) for authorized deployment and
cleanup, the [rollout procedure](PIPELINE.md) for a compatible rollback,
and the [audit and recovery procedure](AUDIT_RECOVERY.md) for backup,
restore, signer rotation, or audit integrity investigation.
