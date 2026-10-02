import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowRight,
  Boxes,
  Cpu,
  FileText,
  Play,
  Plus,
  Search,
} from "lucide-react";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  api,
  ApiError,
  guardedWrite,
  loaded,
  previewVersion,
  publishVersion,
  type Schema,
} from "./api";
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
import { can, useSession } from "./session";

export function usePagination() {
  const [history, set] = useState<string[]>([]);
  return {
    cursor: history.at(-1),
    first: history.length === 0,
    back: () => set((trail) => trail.slice(0, -1)),
    next: (cursor: string) => () => set((trail) => [...trail, cursor]),
  };
}

export function Agents() {
  const { team } = useSession();
  const [search, filter] = useState("");
  const pages = usePagination();
  const result = useQuery({
    queryKey: ["agents", team.id, pages.cursor],
    enabled: can(team, "viewer", "admin"),
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/agents", {
          params: {
            query: { team_id: team.id, limit: 12, cursor: pages.cursor },
          },
        }),
      ),
  });
  const rows =
    result.data?.data.filter((agent) =>
      `${agent.name} ${agent.slug}`
        .toLowerCase()
        .includes(search.toLowerCase()),
    ) ?? [];
  return (
    <>
      <Heading
        title="Agents"
        text="Manage declarative agents and their published versions."
        action={
          can(team, "developer") ? (
            <Link className="button button-primary" to="/agents/new">
              <Plus size={18} />
              New agent
            </Link>
          ) : null
        }
      />
      {!can(team, "viewer", "admin") ? (
        <Empty>Viewer access is required to list agents.</Empty>
      ) : (
        <section className="card">
          <div className="panel-heading">
            <label className="search">
              <Search size={17} />
              <input
                type="search"
                placeholder="Search this page"
                aria-label="Search agents"
                value={search}
                onChange={(e) => filter(e.target.value)}
              />
            </label>
          </div>
          {result.isPending ? (
            <Busy />
          ) : result.error ? (
            <Failure error={result.error} />
          ) : rows.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Agent</th>
                    <th>Status</th>
                    <th>Version</th>
                    <th>Created</th>
                    <th>
                      <span className="sr-only">Open agent</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((agent) => (
                    <tr key={agent.id}>
                      <td>
                        <Link
                          className="resource-link"
                          to={`/agents/${agent.id}`}
                        >
                          <span className="resource-icon">
                            <Cpu size={17} />
                          </span>
                          <span>
                            <strong>{agent.name}</strong>
                            <small>{agent.slug}</small>
                          </span>
                        </Link>
                      </td>
                      <td>
                        <Badge state={agent.enabled ? "enabled" : "disabled"} />
                      </td>
                      <td>
                        {agent.current_version_id ? "Published" : "Unpublished"}
                      </td>
                      <td>{localDate(agent.created_at)}</td>
                      <td>
                        <Link
                          className="row-action"
                          aria-label={`Open ${agent.name}`}
                          to={`/agents/${agent.id}`}
                        >
                          <ArrowRight size={17} />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty>
              {search
                ? "No agents match this page’s search."
                : "This team has no registered agents."}
            </Empty>
          )}
          {result.data && (
            <Pages
              first={pages.first}
              next={
                result.data.next_cursor
                  ? pages.next(result.data.next_cursor)
                  : undefined
              }
              back={pages.back}
            />
          )}
        </section>
      )}
    </>
  );
}

export function NewAgent() {
  const { team, user } = useSession();
  const navigate = useNavigate();
  const cache = useQueryClient();
  const mutation = useMutation({
    mutationFn: async (body: { name: string; slug: string }) =>
      loaded(
        await api.POST("/api/v1/agents", {
          params: { header: { "Idempotency-Key": crypto.randomUUID() } },
          headers: { "X-CSRF-Token": user.csrf_token },
          body: { ...body, team_id: team.id },
        }),
      ),
    onSuccess: (record) => {
      void cache.invalidateQueries({ queryKey: ["agents", team.id] });
      void cache.invalidateQueries({ queryKey: ["overview", team.id] });
      navigate(`/agents/${record.id}`);
    },
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    mutation.mutate({
      name: String(values.get("name")).trim(),
      slug: String(values.get("slug")).trim(),
    });
  }
  return (
    <>
      <Link className="text-link return-link" to="/agents">
        <ArrowLeft size={16} />
        All agents
      </Link>
      <Heading title="New agent" text={`Register an agent in ${team.name}.`} />
      {can(team, "developer") ? (
        <form className="card form-card" onSubmit={submit}>
          <label>
            Agent name
            <input
              required
              name="name"
              placeholder="Infrastructure investigator"
              maxLength={128}
            />
          </label>
          <label>
            Manifest name
            <input
              required
              name="slug"
              placeholder="infrastructure-investigator"
              maxLength={63}
              pattern="[a-z0-9]([a-z0-9\-]*[a-z0-9])?"
            />
            <small>The name must match metadata.name in your manifest.</small>
          </label>
          {mutation.error && <Failure error={mutation.error} />}
          <div className="form-actions">
            <Link to="/agents" className="button button-subtle">
              Cancel
            </Link>
            <button
              className="button button-primary"
              disabled={mutation.isPending}
            >
              Create agent
            </button>
          </div>
        </form>
      ) : (
        <Empty>Developer access is required to register agents.</Empty>
      )}
    </>
  );
}

function Publish({ id }: { id: string }) {
  const { user, team } = useSession();
  const cache = useQueryClient();
  const [manifest, change] = useState("");
  const [verified, verify] = useState<{ input: string; digest: string }>();
  const [fileError, setFileError] = useState("");
  const preview = useMutation({
    mutationFn: (input: string) => previewVersion(id, input, user.csrf_token),
    onSuccess: (digest, input) => verify({ input, digest }),
  });
  const publish = useMutation({
    mutationFn: (input: string) => publishVersion(id, input, user.csrf_token),
    onSuccess: () => {
      verify(undefined);
      change("");
      void cache.invalidateQueries({ queryKey: ["agent", team.id, id] });
      void cache.invalidateQueries({
        queryKey: ["agent-versions", team.id, id],
      });
      void cache.invalidateQueries({ queryKey: ["agents", team.id] });
    },
  });
  return (
    <section className="card form-card">
      <h2>Publish a version</h2>
      <label>
        Import YAML or JSON{" "}
        <input
          type="file"
          accept=".yaml,.yml,.json"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (!file) return;
            if (file.size > 65536) {
              setFileError("The manifest must fit within 64 KiB.");
              return;
            }
            setFileError("");
            void file
              .text()
              .then(change)
              .catch(() =>
                setFileError("The selected file could not be read."),
              );
          }}
        />
      </label>
      <label>
        Manifest
        <textarea
          spellCheck={false}
          className="code"
          rows={11}
          value={manifest}
          onChange={(event) => change(event.target.value)}
          placeholder="Paste your declarative manifest"
        />
      </label>
      {fileError && (
        <div role="alert" className="notice notice-error">
          {fileError}
        </div>
      )}
      {(preview.error || publish.error) && (
        <Failure error={preview.error ?? publish.error} />
      )}
      {verified?.input === manifest && (
        <p className="inline-status" role="status">
          Validation passed <code>{verified.digest.slice(0, 12)}</code>
        </p>
      )}
      {publish.isSuccess && (
        <p className="inline-status" role="status">
          Version published.
        </p>
      )}
      <div className="form-actions">
        <button
          className="button button-subtle"
          disabled={!manifest.trim() || preview.isPending || publish.isPending}
          onClick={() => preview.mutate(manifest)}
        >
          Validate manifest
        </button>
        <button
          className="button button-primary"
          disabled={verified?.input !== manifest || publish.isPending}
          onClick={() => publish.mutate(manifest)}
        >
          Publish version
        </button>
      </div>
    </section>
  );
}

export function AgentDetail() {
  const { id = "" } = useParams();
  const { team } = useSession();
  const pages = usePagination();
  const detail = useQuery({
    queryKey: ["agent", team.id, id],
    queryFn: async () => {
      const record = loaded(
        await api.GET("/api/v1/agents/{agent_id}", {
          params: { path: { agent_id: id } },
        }),
      );
      if (record.team_id !== team.id)
        throw new ApiError(
          404,
          "This agent is unavailable in the selected team.",
        );
      return record;
    },
  });
  const versions = useQuery({
    queryKey: ["agent-versions", team.id, id, pages.cursor],
    enabled: detail.isSuccess,
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/agents/{agent_id}/versions", {
          params: {
            path: { agent_id: id },
            query: { cursor: pages.cursor, limit: 12 },
          },
        }),
      ),
  });
  return (
    <>
      <Link className="text-link return-link" to="/agents">
        <ArrowLeft size={16} />
        All agents
      </Link>
      {detail.isPending ? (
        <Busy />
      ) : detail.error ? (
        <Failure error={detail.error} />
      ) : (
        <>
          <Heading
            title={detail.data.name}
            text={detail.data.slug}
            action={
              <div className="chip-row">
                <Badge state={detail.data.enabled ? "enabled" : "disabled"} />
                {can(team, "admin") && (
                  <AgentAvailability record={detail.data} />
                )}
              </div>
            }
          />
          <div className="detail-grid">
            <section className="card">
              <header className="panel-heading">
                <h2>Published versions</h2>
              </header>
              {versions.isPending ? (
                <Busy />
              ) : versions.error ? (
                <Failure error={versions.error} />
              ) : versions.data.data.length ? (
                <div className="resource-list">
                  {versions.data.data.map((version) => (
                    <details key={version.id} className="resource-details">
                      <summary>
                        <FileText size={17} />
                        <strong>Version {version.version}</strong>
                        <span>{localDate(version.created_at)}</span>
                      </summary>
                      <div className="resource-content">
                        {can(team, "operator") && detail.data.enabled && (
                          <Link
                            className="text-link"
                            to={`/executions/new?agent=${id}&version=${version.id}`}
                          >
                            <Play size={16} />
                            Run this version
                          </Link>
                        )}
                        <p>
                          <strong>Manifest digest</strong>
                          <code>{version.digest}</code>
                        </p>
                        <pre>{JSON.stringify(version.manifest, null, 2)}</pre>
                      </div>
                    </details>
                  ))}
                </div>
              ) : (
                <Empty>No versions have been published.</Empty>
              )}
              {versions.data && (
                <Pages
                  first={pages.first}
                  next={
                    versions.data.next_cursor
                      ? pages.next(versions.data.next_cursor)
                      : undefined
                  }
                  back={pages.back}
                />
              )}
            </section>
            {can(team, "developer") && detail.data.enabled && (
              <Publish key={id} id={id} />
            )}
          </div>
        </>
      )}
    </>
  );
}

function AgentAvailability({ record }: { record: Schema["AgentDetail"] }) {
  const { team, user } = useSession();
  const cache = useQueryClient();
  const [revision, confirm] = useState<number>();
  const action = record.enabled ? "disable" : "enable";
  const mutation = useMutation({
    mutationFn: async ({
      expected,
      reason,
    }: {
      expected: number;
      reason: string;
    }) => {
      const fields = guardedWrite(user.csrf_token, expected);
      return loaded(
        await api.POST("/api/v1/agents/{agent_id}/{action}", {
          ...fields,
          params: { ...fields.params, path: { agent_id: record.id, action } },
          body: { reason },
        }),
      );
    },
    onSuccess: () => {
      confirm(undefined);
    },
    onSettled: () => {
      void cache.invalidateQueries({ queryKey: ["agents", team.id] });
      void cache.invalidateQueries({ queryKey: ["agent", team.id, record.id] });
    },
  });
  return (
    <>
      <button
        className="button button-subtle"
        onClick={() => {
          mutation.reset();
          confirm(record.revision);
        }}
      >
        {action === "enable" ? "Enable agent" : "Disable agent"}
      </button>
      {revision !== undefined && (
        <ReasonDialog
          title={
            action === "enable" ? "Enable this agent?" : "Disable this agent?"
          }
          action={action === "enable" ? "Confirm enable" : "Confirm disable"}
          busy={mutation.isPending}
          error={mutation.error}
          onClose={() => confirm(undefined)}
          onSubmit={(reason) => mutation.mutate({ expected: revision, reason })}
        />
      )}
    </>
  );
}

export function Tools() {
  const { team } = useSession();
  const pages = usePagination();
  const [search, filter] = useState("");
  const result = useQuery({
    queryKey: ["tools", team.id, pages.cursor],
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/tools", {
          params: {
            query: { team_id: team.id, cursor: pages.cursor, limit: 12 },
          },
        }),
      ),
  });
  const rows =
    result.data?.data.filter((tool) =>
      tool.name.toLowerCase().includes(search.toLowerCase()),
    ) ?? [];
  return (
    <>
      <Heading
        title="Tool registry"
        text="Schemas and risk levels for tools approved for this team."
      />
      <section className="card">
        <header className="panel-heading">
          <label className="search">
            <Search size={17} />
            <input
              type="search"
              placeholder="Search this page"
              aria-label="Search tools"
              value={search}
              onChange={(event) => filter(event.target.value)}
            />
          </label>
        </header>
        {result.isPending ? (
          <Busy />
        ) : result.error ? (
          <Failure error={result.error} />
        ) : rows.length ? (
          <div className="resource-list">
            {rows.map((tool) => (
              <details key={tool.id} className="resource-details">
                <summary>
                  <Boxes size={17} />
                  <strong>{tool.name}</strong>
                  <Badge state={tool.risk} />
                  <small>v{tool.version}</small>
                </summary>
                <div className="resource-content schema-grid">
                  <div>
                    <h3>Input schema</h3>
                    <pre>{JSON.stringify(tool.input_schema, null, 2)}</pre>
                  </div>
                  <div>
                    <h3>Output schema</h3>
                    <pre>{JSON.stringify(tool.output_schema, null, 2)}</pre>
                  </div>
                </div>
              </details>
            ))}
          </div>
        ) : (
          <Empty>
            {search
              ? "No tools match this page’s search."
              : "No approved tool versions are available."}
          </Empty>
        )}
        {result.data && (
          <Pages
            first={pages.first}
            next={
              result.data.next_cursor
                ? pages.next(result.data.next_cursor)
                : undefined
            }
            back={pages.back}
          />
        )}
      </section>
    </>
  );
}
