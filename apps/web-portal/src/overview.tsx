import { useQuery } from "@tanstack/react-query";
import { Activity, ArrowUpRight, Clock3, Cpu, PlayCircle } from "lucide-react";
import { Link } from "react-router-dom";
import { api, loaded } from "./api";
import { Badge, Busy, Empty, Failure, Heading } from "./components";
import { useSession } from "./session";

export function Overview() {
  const { team } = useSession();
  const result = useQuery({
    queryKey: ["overview", team.id],
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/overview", {
          params: { query: { team_id: team.id } },
        }),
      ),
  });
  return (
    <>
      <Heading
        title="Overview"
        text={`Execution and registry activity for ${team.name}.`}
      />
      {result.isPending ? (
        <Busy />
      ) : result.error ? (
        <Failure error={result.error} />
      ) : (
        <>
          <div className="summary-grid">
            <article className="card summary">
              <div>
                <span>Registered agents</span>
                <Cpu size={18} />
              </div>
              <strong>{result.data.agents}</strong>
            </article>
            <article className="card summary">
              <div>
                <span>Total executions</span>
                <PlayCircle size={18} />
              </div>
              <strong>
                {Object.values(result.data.executions).reduce(
                  (sum, value) => sum + value,
                  0,
                )}
              </strong>
            </article>
            <article className="card summary">
              <div>
                <span>Running</span>
                <Activity size={18} />
              </div>
              <strong>{result.data.executions.RUNNING ?? 0}</strong>
            </article>
            <article className="card summary">
              <div>
                <span>Pending approvals</span>
                <Clock3 size={18} />
              </div>
              <strong>{result.data.pending_approvals}</strong>
            </article>
          </div>
          <section className="card">
            <header className="panel-heading">
              <h2>Execution states</h2>
            </header>
            {Object.entries(result.data.executions).length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>State</th>
                      <th>Executions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(result.data.executions).map(
                      ([state, count]) => (
                        <tr key={state}>
                          <td>
                            <Badge state={state} />
                          </td>
                          <td>{count}</td>
                        </tr>
                      ),
                    )}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty>No executions have been submitted for this team.</Empty>
            )}
          </section>
          <Link to="/agents" className="text-link">
            Open agent registry <ArrowUpRight size={16} />
          </Link>
        </>
      )}
    </>
  );
}
