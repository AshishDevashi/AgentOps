import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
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

const states: Schema["Approval"]["state"][] = [
  "PENDING",
  "APPROVED",
  "REJECTED",
  "EXPIRED",
  "INVALIDATED",
  "CONSUMED",
];
type Choice = {
  decision: "approve" | "reject";
  revision: number;
  digest: string;
};

export function Approvals() {
  const { team } = useSession();
  const [filter, setFilter] = useState("PENDING");
  return (
    <>
      <Heading
        title="Approvals"
        text="Review tool requests that require an independent decision."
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
              {state.toLowerCase()}
            </option>
          ))}
        </select>
      </label>
      <Queue
        key={`${team.id}:${filter}`}
        state={states.find((state) => state === filter)}
      />
    </>
  );
}

function Queue({ state }: { state?: Schema["Approval"]["state"] }) {
  const { team } = useSession();
  const pages = usePagination();
  const data = useQuery({
    queryKey: ["approvals", team.id, state, pages.cursor],
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/approvals", {
          params: {
            query: { team_id: team.id, state, limit: 12, cursor: pages.cursor },
          },
        }),
      ),
  });
  return (
    <section className="card">
      {data.isPending ? (
        <Busy />
      ) : data.error ? (
        <Failure error={data.error} />
      ) : data.data.data.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Tool</th>
                <th>State</th>
                <th>Risk</th>
                <th>Expires</th>
              </tr>
            </thead>
            <tbody>
              {data.data.data.map((row) => (
                <tr key={row.id}>
                  <td>
                    <Link className="text-link" to={`/approvals/${row.id}`}>
                      {row.tool}
                    </Link>
                    <small className="muted block">{row.id.slice(0, 8)}</small>
                  </td>
                  <td>
                    <Badge state={row.state} />
                  </td>
                  <td>
                    <Badge state={row.risk} />
                  </td>
                  <td>{localDate(row.expires_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>No approvals match this view.</Empty>
      )}
      {data.data && (
        <Pages
          first={pages.first}
          next={
            data.data.next_cursor
              ? pages.next(data.data.next_cursor)
              : undefined
          }
          back={pages.back}
        />
      )}
    </section>
  );
}

export function ApprovalDetail() {
  const { id = "" } = useParams();
  const { team, user } = useSession();
  const cache = useQueryClient();
  const [choice, choose] = useState<Choice>();
  const result = useQuery({
    queryKey: ["approval", team.id, id],
    refetchInterval: (query) =>
      query.state.data?.state === "PENDING" ? 2000 : false,
    queryFn: async () => {
      const result = loaded(
        await api.GET("/api/v1/approvals/{approval_id}", {
          params: { path: { approval_id: id } },
        }),
      );
      if (result.team_id !== team.id)
        throw new ApiError(
          404,
          "Approval is unavailable in the selected team.",
        );
      return result;
    },
  });
  const mutation = useMutation({
    mutationFn: async ({ item, reason }: { item: Choice; reason: string }) => {
      const fields = guardedWrite(user.csrf_token, item.revision);
      return loaded(
        await api.POST("/api/v1/approvals/{approval_id}/{decision}", {
          ...fields,
          params: {
            ...fields.params,
            path: { approval_id: id, decision: item.decision },
          },
          body: { reason, digest: item.digest },
        }),
      );
    },
    onSuccess: (item) => {
      choose(undefined);
      cache.setQueryData(["approval", team.id, id], item);
      void cache.invalidateQueries({ queryKey: ["approvals", team.id] });
      void cache.invalidateQueries({ queryKey: ["overview", team.id] });
    },
    onError: () => {
      void result.refetch();
    },
  });
  function open(decision: Choice["decision"], item: Schema["Approval"]) {
    mutation.reset();
    choose({ decision, revision: item.revision, digest: item.digest });
  }
  return (
    <>
      <Link className="text-link return-link" to="/approvals">
        <ArrowLeft size={16} />
        All approvals
      </Link>
      {result.isPending ? (
        <Busy />
      ) : result.error ? (
        <Failure error={result.error} />
      ) : (
        <>
          <Heading
            title="Approval details"
            text={result.data.tool}
            action={<Badge state={result.data.state} />}
          />
          <div className="detail-grid">
            <section className="card form-card">
              <h2>Requested invocation</h2>
              <dl className="facts">
                <div>
                  <dt>Tool version</dt>
                  <dd>{result.data.tool_version}</dd>
                </div>
                <div>
                  <dt>Agent version</dt>
                  <dd>{result.data.agent_version}</dd>
                </div>
                <div>
                  <dt>Environment</dt>
                  <dd>{result.data.environment}</dd>
                </div>
                <div>
                  <dt>Risk</dt>
                  <dd>
                    <Badge state={result.data.risk} />
                  </dd>
                </div>
                <div>
                  <dt>Policy epoch</dt>
                  <dd>{result.data.policy_epoch}</dd>
                </div>
                <div>
                  <dt>Expires</dt>
                  <dd>{localDate(result.data.expires_at)}</dd>
                </div>
                <div>
                  <dt>Invocation digest</dt>
                  <dd>
                    <code>{result.data.digest}</code>
                  </dd>
                </div>
              </dl>
              <Link
                className="text-link"
                to={`/executions/${result.data.execution_id}`}
              >
                Open execution
              </Link>
            </section>
            <section className="card form-card">
              <h2>Arguments for review</h2>
              <pre className="data-block">
                {JSON.stringify(result.data.args_redacted, null, 2)}
              </pre>
              {result.data.decision_reason && (
                <p>
                  <strong>Decision reason</strong>
                  <br />
                  {result.data.decision_reason}
                </p>
              )}
              {can(team, "approver") &&
                result.data.requester_id !== user.user.id &&
                result.data.state === "PENDING" && (
                  <div className="form-actions">
                    <button
                      className="button button-subtle"
                      onClick={() => open("reject", result.data)}
                    >
                      Reject
                    </button>
                    <button
                      className="button button-primary"
                      onClick={() => open("approve", result.data)}
                    >
                      Approve
                    </button>
                  </div>
                )}
            </section>
          </div>
          {choice && (
            <ReasonDialog
              title={
                choice.decision === "approve"
                  ? "Approve this invocation?"
                  : "Reject this invocation?"
              }
              action={
                choice.decision === "approve"
                  ? "Confirm approval"
                  : "Confirm rejection"
              }
              busy={mutation.isPending}
              error={mutation.error}
              onClose={() => choose(undefined)}
              onSubmit={(reason) => mutation.mutate({ item: choice, reason })}
            >
              <div className="break-anywhere">
                <strong>{result.data.tool}</strong>
                <br />
                <code>{choice.digest}</code>
              </div>
            </ReasonDialog>
          )}
        </>
      )}
    </>
  );
}
