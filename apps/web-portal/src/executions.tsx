import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Play, XCircle } from "lucide-react";
import { useCallback, useState } from "react";
import type { FormEvent } from "react";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { api, ApiError, guardedWrite, loaded, type Schema } from "./api";
import {
  Badge,
  Busy,
  Empty,
  Failure,
  Heading,
  localDate,
  Pages,
  ReasonDialog,
} from "./components";
import { usePagination } from "./registry";
import { can, useSession } from "./session";
import { Timeline, type ExecutionStateUpdate } from "./timeline";
import { traceLink, useWorkspace } from "./workspace";

const states: Schema["Execution"]["state"][] = [
  "QUEUED",
  "RUNNING",
  "WAITING_APPROVAL",
  "CANCELLING",
  "CANCELLED",
  "SUCCEEDED",
  "FAILED",
  "TIMED_OUT",
  "NEEDS_RECONCILIATION",
];

export function Executions() {
  const { team } = useSession();
  const [filter, setFilter] = useState("");
  return (
    <>
      <Heading
        title="Executions"
        text="Review agent runs, results, and approvals."
        action={
          can(team, "operator") && (
            <Link className="button button-primary" to="/executions/new">
              <Play size={17} />
              New execution
            </Link>
          )
        }
      />
      <label className="inline-filter">
        State
        <select
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        >
          <option value="">All states</option>
          {states.map((state) => (
            <option key={state} value={state}>
              {state.toLowerCase().replaceAll("_", " ")}
            </option>
          ))}
        </select>
      </label>
      <ExecutionList
        key={`${team.id}:${filter}`}
        state={states.find((state) => state === filter)}
      />
    </>
  );
}

function ExecutionList({ state }: { state?: Schema["Execution"]["state"] }) {
  const { team } = useSession();
  const pages = usePagination();
  const runs = useQuery({
    queryKey: ["executions", team.id, state, pages.cursor],
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/executions", {
          params: {
            query: { team_id: team.id, state, cursor: pages.cursor, limit: 12 },
          },
        }),
      ),
  });
  return (
    <section className="card">
      {runs.isPending ? (
        <Busy />
      ) : runs.error ? (
        <Failure error={runs.error} />
      ) : runs.data.data.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Execution</th>
                <th>State</th>
                <th>Submitted</th>
              </tr>
            </thead>
            <tbody>
              {runs.data.data.map((run) => (
                <tr key={run.id}>
                  <td>
                    <Link className="text-link" to={`/executions/${run.id}`}>
                      {run.task_redacted.slice(0, 85)}
                    </Link>
                    <small className="muted block">{run.id.slice(0, 8)}</small>
                  </td>
                  <td>
                    <Badge state={run.state} />
                  </td>
                  <td>{localDate(run.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>No executions match this view.</Empty>
      )}
      {runs.data && (
        <Pages
          first={pages.first}
          next={
            runs.data.next_cursor
              ? pages.next(runs.data.next_cursor)
              : undefined
          }
          back={pages.back}
        />
      )}
    </section>
  );
}

export function NewExecution() {
  const { team, user } = useSession();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [agent, selectAgent] = useState(params.get("agent") ?? "");
  const [version, selectVersion] = useState("");
  const agents = useQuery({
    queryKey: ["agents", team.id, "picker"],
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/agents", {
          params: { query: { team_id: team.id, limit: 100 } },
        }),
      ),
  });
  const versions = useQuery({
    queryKey: ["agent-versions", team.id, agent, "picker"],
    enabled: Boolean(agent),
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/agents/{agent_id}/versions", {
          params: { path: { agent_id: agent }, query: { limit: 100 } },
        }),
      ),
  });
  const profiles = useQuery({
    queryKey: ["settings", team.id],
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/settings", {
          params: { query: { team_id: team.id } },
        }),
      ),
  });
  const selected = versions.data?.data.find(
    (entry) =>
      entry.id === version ||
      (version === "" && entry.id === params.get("version")),
  );
  const environment = profiles.data?.profiles.find(
    (profile) => profile.environment_id === selected?.environment_id,
  );
  const cache = useQueryClient();
  const mutation = useMutation({
    mutationFn: async (task: string) => {
      if (!selected) throw new Error("Choose an agent version.");
      return loaded(
        await api.POST("/api/v1/executions", {
          params: { header: { "Idempotency-Key": crypto.randomUUID() } },
          headers: { "X-CSRF-Token": user.csrf_token },
          body: {
            team_id: team.id,
            agent_version_id: selected.id,
            environment_id: selected.environment_id,
            task,
          },
        }),
      );
    },
    onSuccess: (run) => {
      void cache.invalidateQueries({ queryKey: ["executions", team.id] });
      void cache.invalidateQueries({ queryKey: ["overview", team.id] });
      navigate(`/executions/${run.id}`);
    },
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate(
      String(new FormData(event.currentTarget).get("task")).trim(),
    );
  }
  const error =
    mutation.error ?? agents.error ?? versions.error ?? profiles.error;
  return (
    <>
      <Link className="text-link return-link" to="/executions">
        <ArrowLeft size={16} />
        All executions
      </Link>
      <Heading
        title="New execution"
        text="Select a published version and describe the task."
      />
      {can(team, "operator") ? (
        <form className="card form-card" onSubmit={submit}>
          <label>
            Agent
            <select
              value={agent}
              required
              onChange={(event) => {
                selectAgent(event.target.value);
                selectVersion("");
              }}
            >
              <option value="">Select an agent</option>
              {agents.data?.data
                .filter((item) => item.enabled && item.current_version_id)
                .map((item) => (
                  <option value={item.id} key={item.id}>
                    {item.name}
                  </option>
                ))}
            </select>
          </label>
          <label>
            Published version
            <select
              required
              value={selected?.id ?? ""}
              onChange={(event) => selectVersion(event.target.value)}
            >
              <option value="">Select a version</option>
              {versions.data?.data.map((item) => (
                <option value={item.id} key={item.id}>
                  Version {item.version}
                </option>
              ))}
            </select>
          </label>
          {selected && (
            <p>
              <strong>Environment</strong>{" "}
              {environment
                ? `${environment.environment} · ${environment.region}`
                : selected.environment_id}
            </p>
          )}
          <label>
            Task
            <textarea name="task" rows={5} required maxLength={16384} />
          </label>
          {error && <Failure error={error} />}
          {agents.isPending && <Busy />}
          <div className="form-actions">
            <button
              className="button button-primary"
              disabled={!selected || mutation.isPending}
            >
              Start execution
            </button>
          </div>
        </form>
      ) : (
        <Empty>Operator access is required to start executions.</Empty>
      )}
    </>
  );
}

export function ExecutionDetail() {
  const { id = "" } = useParams();
  const { team, user } = useSession();
  const workspace = useWorkspace(can(team, "admin", "auditor"));
  const [dialog, show] = useState<number>();
  const cache = useQueryClient();
  const update = useCallback(
    (update?: ExecutionStateUpdate) => {
      const queryKey = ["execution", team.id, id];
      if (!update) {
        void cache.invalidateQueries({ queryKey });
        return;
      }
      const state = states.find((state) => state === update.state);
      if (state)
        cache.setQueryData<Schema["Execution"]>(queryKey, (current) =>
          current && update.revision > current.revision
            ? { ...current, state, revision: update.revision }
            : current,
        );
    },
    [cache, team.id, id],
  );
  const result = useQuery({
    queryKey: ["execution", team.id, id],
    queryFn: async () => {
      const result = loaded(
        await api.GET("/api/v1/executions/{execution_id}", {
          params: { path: { execution_id: id } },
        }),
      );
      if (result.team_id !== team.id)
        throw new ApiError(
          404,
          "Execution is unavailable in the selected team.",
        );
      return result;
    },
  });
  const mutation = useMutation({
    mutationFn: async ({
      reason,
      revision,
    }: {
      reason: string;
      revision: number;
    }) => {
      const fields = guardedWrite(user.csrf_token, revision);
      return loaded(
        await api.POST("/api/v1/executions/{execution_id}/cancel", {
          ...fields,
          params: { ...fields.params, path: { execution_id: id } },
          body: { reason },
        }),
      );
    },
    onSuccess: () => {
      show(undefined);
      update();
    },
    onError: () => update(),
  });
  const trace =
    result.data &&
    traceLink(workspace.data?.grafana_origin, result.data.trace_id);
  return (
    <>
      <Link className="text-link return-link" to="/executions">
        <ArrowLeft size={16} />
        All executions
      </Link>
      {result.isPending ? (
        <Busy />
      ) : result.error ? (
        <Failure error={result.error} />
      ) : (
        <>
          <Heading
            title={`Execution ${id.slice(0, 8)}`}
            action={<Badge state={result.data.state} />}
          />
          <div className="detail-grid">
            <section className="card form-card">
              <h2>Execution details</h2>
              <div>
                <small className="muted">Task</small>
                <p className="preserve">{result.data.task_redacted}</p>
              </div>
              {result.data.result_redacted && (
                <div>
                  <small className="muted">Result</small>
                  <p className="preserve">{result.data.result_redacted}</p>
                </div>
              )}
              <div>
                <small className="muted">Trace ID</small>
                <p>
                  <code>{result.data.trace_id}</code>
                </p>
                {trace && (
                  <a
                    className="text-link"
                    href={trace}
                    target="_blank"
                    rel="noreferrer"
                  >
                    View trace in Grafana
                  </a>
                )}
              </div>
              {["QUEUED", "RUNNING", "WAITING_APPROVAL"].includes(
                result.data.state,
              ) &&
                (can(team, "admin") ||
                  (can(team, "operator") &&
                    user.user.id === result.data.requester_id)) && (
                  <button
                    className="button button-subtle"
                    onClick={() => {
                      mutation.reset();
                      show(result.data.revision);
                    }}
                  >
                    <XCircle size={17} />
                    Cancel execution
                  </button>
                )}
            </section>
            <Timeline key={id} id={id} onUpdate={update} />
          </div>
          {dialog !== undefined && (
            <ReasonDialog
              title="Cancel execution?"
              action="Confirm cancellation"
              busy={mutation.isPending}
              error={mutation.error}
              onClose={() => show(undefined)}
              onSubmit={(reason) =>
                mutation.mutate({ reason, revision: dialog })
              }
            >
              <p>
                Cancellation stops new work. A dispatch already underway may
                still complete.
              </p>
            </ReasonDialog>
          )}
        </>
      )}
    </>
  );
}
