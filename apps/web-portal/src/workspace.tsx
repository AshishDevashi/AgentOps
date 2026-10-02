import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Download } from "lucide-react";
import { useState } from "react";
import { api, loaded, type Schema } from "./api";
import {
  Badge,
  Busy,
  Empty,
  Failure,
  Heading,
  localDate,
  Pages,
} from "./components";
import { usePagination } from "./registry";
import { useSession } from "./session";

export function useWorkspace(enabled = true) {
  const { team } = useSession();
  return useQuery({
    queryKey: ["settings", team.id],
    enabled,
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/settings", {
          params: { query: { team_id: team.id } },
        }),
      ),
  });
}

export function traceLink(
  origin: string | null | undefined,
  traceId: string,
): string | undefined {
  if (!origin || !URL.canParse(origin) || !/^[a-f0-9]{32}$/.test(traceId))
    return;
  const url = new URL(origin);
  if (
    (url.protocol !== "https:" &&
      (url.protocol !== "http:" || url.hostname !== "127.0.0.1")) ||
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    url.pathname !== "/"
  )
    return;
  url.pathname = "/explore";
  url.searchParams.set("schemaVersion", "1");
  url.searchParams.set(
    "panes",
    JSON.stringify({
      trace: {
        datasource: "agentops-tempo",
        queries: [
          {
            refId: "A",
            queryType: "traceql",
            query: traceId,
            datasource: { type: "tempo", uid: "agentops-tempo" },
          },
        ],
        range: { from: "now-1h", to: "now" },
      },
    }),
  );
  return url.href;
}

export function Settings() {
  const { team } = useSession();
  const workspace = useWorkspace();
  return (
    <>
      <Heading title="Team settings" text={team.name} />
      <section className="card form-card">
        <h2>Your team roles</h2>
        <div className="chip-row">
          {team.roles.map((role) => (
            <Badge key={role} state={role} />
          ))}
        </div>
      </section>
      <section className="card">
        <header className="panel-heading">
          <h2>Environment profiles</h2>
        </header>
        {workspace.isPending ? (
          <Busy />
        ) : workspace.error ? (
          <Failure error={workspace.error} />
        ) : workspace.data.profiles.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Profile</th>
                  <th>Environment</th>
                  <th>Region</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {workspace.data.profiles.map((profile) => (
                  <tr key={profile.id}>
                    <td>{profile.alias}</td>
                    <td>
                      {profile.environment}
                      {profile.sandbox ? " · Sandbox" : ""}
                    </td>
                    <td>{profile.region}</td>
                    <td>
                      <Badge state={profile.enabled ? "enabled" : "disabled"} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No environment profiles are configured for this team.</Empty>
        )}
      </section>
    </>
  );
}

export function Observability() {
  const { team } = useSession();
  const workspace = useWorkspace();
  const usage = useQuery({
    queryKey: ["usage", team.id],
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/usage", {
          params: { query: { team_id: team.id } },
        }),
      ),
  });
  const grafana = workspace.data?.grafana_origin;
  return (
    <>
      <Heading
        title="Observability"
        text="Team model usage and access to infrastructure dashboards."
        action={
          grafana && (
            <a
              className="button button-subtle"
              href={grafana}
              rel="noreferrer"
              target="_blank"
            >
              Open Grafana <ArrowUpRight size={16} />
            </a>
          )
        }
      />
      <section className="card">
        <header className="panel-heading">
          <h2>Model usage · last seven days</h2>
        </header>
        {usage.isPending ? (
          <Busy />
        ) : usage.error ? (
          <Failure error={usage.error} />
        ) : usage.data.data.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Provider</th>
                  <th>Input tokens</th>
                  <th>Output tokens</th>
                  <th>Estimated cost</th>
                </tr>
              </thead>
              <tbody>
                {usage.data.data.map((row) => (
                  <tr key={row.provider}>
                    <td>{row.provider}</td>
                    <td>{row.input_tokens.toLocaleString()}</td>
                    <td>{row.output_tokens.toLocaleString()}</td>
                    <td>
                      ${(row.estimated_cost_microusd / 1000000).toFixed(6)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No metered model usage in this period.</Empty>
        )}
      </section>
      {workspace.error && <Failure error={workspace.error} />}
    </>
  );
}

type Filters = { execution?: string; from?: string; to?: string };

export function Audit() {
  const { team } = useSession();
  const [filters, set] = useState<Filters>({});
  return (
    <>
      <Heading
        title="Audit log"
        text="Inspect redacted, append-only events for the selected team."
      />
      <form
        className="card audit-filter"
        onSubmit={(event) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          const from = String(values.get("from"));
          const to = String(values.get("to"));
          set({
            execution: String(values.get("execution")).trim() || undefined,
            from: from ? new Date(from).toISOString() : undefined,
            to: to ? new Date(to).toISOString() : undefined,
          });
        }}
      >
        <label>
          Execution ID
          <input name="execution" pattern="[a-f0-9\-]{36}" />
        </label>
        <label>
          From
          <input name="from" type="datetime-local" />
        </label>
        <label>
          To
          <input name="to" type="datetime-local" />
        </label>
        <button className="button button-primary">Apply filters</button>
      </form>
      <AuditResults
        key={`${team.id}:${JSON.stringify(filters)}`}
        filters={filters}
      />
    </>
  );
}

function exportAudit(rows: Schema["Event"][]) {
  const blob = new Blob([JSON.stringify(rows, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "agentops-audit-page.json";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function AuditResults({ filters }: { filters: Filters }) {
  const { team } = useSession();
  const pages = usePagination();
  const log = useQuery({
    queryKey: ["audit", team.id, filters, pages.cursor],
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/audit/events", {
          params: {
            query: {
              team_id: team.id,
              execution_id: filters.execution,
              from: filters.from,
              to: filters.to,
              cursor: pages.cursor,
              limit: 12,
            },
          },
        }),
      ),
  });
  return (
    <section className="card">
      <header className="panel-heading">
        <h2>Events</h2>
        {log.data?.data.length ? (
          <button
            className="button button-subtle"
            onClick={() => exportAudit(log.data.data)}
          >
            <Download size={16} />
            Export this page
          </button>
        ) : null}
      </header>
      {log.isPending ? (
        <Busy />
      ) : log.error ? (
        <Failure error={log.error} />
      ) : log.data.data.length ? (
        <div className="resource-list">
          {log.data.data.map((record) => (
            <details className="resource-details" key={record.id}>
              <summary>
                <strong>{record.action}</strong>
                <Badge state={record.outcome} />
                <span>{localDate(record.created_at)}</span>
              </summary>
              <div className="resource-content">
                <dl className="facts">
                  <div>
                    <dt>Sequence</dt>
                    <dd>{record.sequence}</dd>
                  </div>
                  <div>
                    <dt>Trace ID</dt>
                    <dd>
                      <code>{record.trace_id}</code>
                    </dd>
                  </div>
                  <div>
                    <dt>Event hash</dt>
                    <dd>
                      <code>{record.event_hash}</code>
                    </dd>
                  </div>
                </dl>
                <pre>{JSON.stringify(record.metadata_redacted, null, 2)}</pre>
              </div>
            </details>
          ))}
        </div>
      ) : (
        <Empty>No audit records match the selected filters.</Empty>
      )}
      {log.data && (
        <Pages
          first={pages.first}
          next={
            log.data.next_cursor ? pages.next(log.data.next_cursor) : undefined
          }
          back={pages.back}
        />
      )}
    </section>
  );
}
