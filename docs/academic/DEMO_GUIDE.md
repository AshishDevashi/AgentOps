# Demonstration guide

## Automated examiner run

```sh
make bootstrap
pnpm --filter @agentops/web-portal exec playwright install chromium
AGENTOPS_CAPTURE_DEMO=1 make demo
```

This runs five pinned synthetic manifests, executes approved reads, then
checks rejection, an out-of-scope resource, approval, audit, trace and
metrics. Browser screenshots and WebM recordings of the operator and
approver sessions are written under `.local/release/demo/`. The terminal
records browser and provider fixture evidence while all services remain
on loopback.

## Presenter run

1. Generate a disposable Grafana password with
   `export AGENTOPS_GRAFANA_PASSWORD="$(openssl rand -hex 16)"`.
   Run `make demo-serve` and open its printed portal address. Use
   `local-operator` and `local-operator-demo`.
2. Select **Platform**. In **Agents**, create
   `aws-infrastructure-investigator`. Paste its versioned manifest from
   `agents/aws-infrastructure-investigator/v1.yaml`, validate and publish.
   In **Executions**, select the published version and run
   `synthetic:reference walkthrough`. Show the scoped reads, report and
   timeline.
3. Repeat for `incident-investigator` with
   `synthetic:forbidden resource`. Show the denial line.
4. For `sandbox-remediator` use `synthetic:approved remediation`. Open
   the same portal in a separate browser session and sign in with
   `local-approver` and `local-approver-demo`. Select **Platform** and
   open the exact approval. Inspect the canonical arguments, digest and
   revision before confirming.
5. Open the completed execution, inspect the audit events and copy its
   trace ID. Sign in to the printed Grafana origin as `local-observer`
   using the generated password. Query Tempo and the dispatch metrics.
6. Run `synthetic:rejected remediation` for the same agent and reject
   independently. Show the rejected decision and absence of the fake
   reboot. Stop the disposable stack with **Ctrl-C**.

Use the [operations runbook](../runbooks/OPERATIONS.md) for persistent
local setup. The [release evidence](../progress/FINAL_RELEASE_STATUS.md)
documents gates that need external validation.
