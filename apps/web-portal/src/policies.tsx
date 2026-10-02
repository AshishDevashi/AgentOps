import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, guardedWrite, loaded, type Schema } from "./api";
import { Badge, Busy, Empty, Failure, Heading, Pages } from "./components";
import { usePagination } from "./registry";
import { can, useSession } from "./session";

export function Policies() {
  const { team } = useSession();
  const pages = usePagination();
  const [selected, select] = useState("");
  const result = useQuery({
    queryKey: ["policies", team.id, pages.cursor],
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/policies", {
          params: {
            query: { team_id: team.id, cursor: pages.cursor, limit: 12 },
          },
        }),
      ),
  });
  const policy = result.data?.data.find((item) => item.id === selected);
  return (
    <>
      <Heading
        title="Policies"
        text="Review active epochs, draft constrained rules, and preview decisions."
      />
      <div className="detail-grid">
        <section className="card">
          <header className="panel-heading">
            <h2>Policy registry</h2>
          </header>
          {result.isPending ? (
            <Busy />
          ) : result.error ? (
            <Failure error={result.error} />
          ) : result.data.data.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Policy</th>
                    <th>Epoch</th>
                  </tr>
                </thead>
                <tbody>
                  {result.data.data.map((policy) => (
                    <tr key={policy.id}>
                      <td>
                        <button
                          className="text-link"
                          onClick={() => select(policy.id)}
                        >
                          {policy.slug}
                        </button>
                      </td>
                      <td>{policy.epoch || "Draft only"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty>No policies are available.</Empty>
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
        {can(team, "admin") && <Draft onSave={select} />}
      </div>
      {policy && <PolicyVersions key={policy.id} policy={policy} />}
    </>
  );
}

function Draft({ onSave }: { onSave: (id: string) => void }) {
  const { team, user } = useSession();
  const cache = useQueryClient();
  const mutation = useMutation({
    mutationFn: async ({ slug, source }: { slug: string; source: string }) => {
      let value: unknown;
      try {
        value = JSON.parse(source);
      } catch {
        throw new Error("Enter a valid JSON array of policy rules.");
      }
      if (!Array.isArray(value) || value.length > 100)
        throw new Error("Enter an array of up to 100 policy rules.");
      return loaded(
        await api.POST("/api/v1/policies", {
          params: { header: { "Idempotency-Key": crypto.randomUUID() } },
          headers: { "X-CSRF-Token": user.csrf_token },
          body: { team_id: team.id, slug, rules: value as Schema["Rule"][] },
        }),
      );
    },
    onSuccess: (version) => {
      void cache.invalidateQueries({ queryKey: ["policies", team.id] });
      void cache.invalidateQueries({
        queryKey: ["policy-versions", team.id, version.policy_id],
      });
      onSave(version.policy_id);
    },
  });
  return (
    <form
      className="card form-card"
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        mutation.mutate({
          slug: String(data.get("slug")),
          source: String(data.get("rules")),
        });
      }}
    >
      <h2>Draft policy version</h2>
      <label>
        Policy name
        <input
          name="slug"
          required
          maxLength={63}
          pattern="[a-z0-9]([a-z0-9\-]*[a-z0-9])?"
        />
      </label>
      <label>
        Rules JSON
        <textarea
          name="rules"
          className="code"
          spellCheck={false}
          rows={7}
          required
          defaultValue="[]"
        />
        <small>
          Rules use tool, decision, environments, and optional resource aliases
          or tags.
        </small>
      </label>
      {mutation.error && <Failure error={mutation.error} />}
      {mutation.isSuccess && (
        <p className="inline-status" role="status">
          Draft version {mutation.data.version} created.
        </p>
      )}
      <div className="form-actions">
        <button className="button button-primary" disabled={mutation.isPending}>
          Save draft
        </button>
      </div>
    </form>
  );
}

function PolicyVersions({ policy }: { policy: Schema["PolicyView"] }) {
  const { team, user } = useSession();
  const cache = useQueryClient();
  const pages = usePagination();
  const [chosen, select] = useState(policy.active_version_id ?? "");
  const [activating, confirm] = useState(false);
  const result = useQuery({
    queryKey: ["policy-versions", team.id, policy.id, pages.cursor],
    queryFn: async () =>
      loaded(
        await api.GET("/api/v1/policies/{policy_id}/versions", {
          params: {
            path: { policy_id: policy.id },
            query: { cursor: pages.cursor, limit: 12 },
          },
        }),
      ),
  });
  const selected = result.data?.data.find((version) => chosen === version.id);
  const activate = useMutation({
    mutationFn: async (versionId: string) => {
      const fields = guardedWrite(user.csrf_token, policy.revision);
      return loaded(
        await api.POST("/api/v1/policies/{policy_id}/activate", {
          ...fields,
          params: { ...fields.params, path: { policy_id: policy.id } },
          body: { version_id: versionId },
        }),
      );
    },
    onSettled: () => {
      void cache.invalidateQueries({ queryKey: ["policies", team.id] });
    },
    onSuccess: () => confirm(false),
  });
  return (
    <div className="detail-grid">
      <section className="card form-card">
        <h2>{policy.slug} versions</h2>
        {result.isPending ? (
          <Busy />
        ) : result.error ? (
          <Failure error={result.error} />
        ) : result.data.data.length ? (
          <label>
            Version
            <select
              value={chosen}
              onChange={(event) => {
                select(event.target.value);
                confirm(false);
              }}
            >
              <option value="">Select a version</option>
              {result.data.data.map((version) => (
                <option key={version.id} value={version.id}>
                  Version {version.version}
                  {version.id === policy.active_version_id ? " · Active" : ""}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <Empty>No versions have been published for this policy.</Empty>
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
        {selected && (
          <pre className="data-block">
            {JSON.stringify(selected.rules.rules, null, 2)}
          </pre>
        )}
        {activate.error && <Failure error={activate.error} />}
        {selected &&
          can(team, "admin") &&
          selected.id !== policy.active_version_id && (
            <div className="form-actions">
              {activating ? (
                <>
                  <p>
                    Activation advances the policy epoch and invalidates
                    outstanding approvals.
                  </p>
                  <button
                    className="button button-subtle"
                    onClick={() => confirm(false)}
                  >
                    Cancel
                  </button>
                  <button
                    className="button button-primary"
                    disabled={activate.isPending}
                    onClick={() => activate.mutate(selected.id)}
                  >
                    Confirm activation
                  </button>
                </>
              ) : (
                <button
                  className="button button-subtle"
                  onClick={() => confirm(true)}
                >
                  Activate version
                </button>
              )}
            </div>
          )}
      </section>
      {selected && <PolicyPreview key={selected.id} versionId={selected.id} />}
    </div>
  );
}

function PolicyPreview({ versionId }: { versionId: string }) {
  const { team } = useSession();
  const check = useMutation({
    mutationFn: async (input: Schema["PreviewInput"]) =>
      loaded(
        await api.POST("/api/v1/policies/evaluate", {
          body: { team_id: team.id, policy_version_id: versionId, input },
        }),
      ),
  });
  return (
    <form
      className="card form-card"
      onSubmit={(event) => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        const alias = String(fields.get("alias")).trim();
        check.mutate({
          tool: {
            name: String(fields.get("tool")).trim(),
            version: Number(fields.get("version")),
          },
          environment: String(fields.get("environment")).trim(),
          resource: { known: fields.has("known"), alias: alias || null },
          budget_remaining: Number(fields.get("budget")),
        });
      }}
    >
      <h2>Synthetic policy preview</h2>
      <label>
        Tool name
        <input required name="tool" placeholder="aws.ec2.list_instances" />
      </label>
      <label>
        Tool version
        <input required name="version" type="number" defaultValue={1} min={1} />
      </label>
      <label>
        Environment
        <input required name="environment" defaultValue="sandbox" />
      </label>
      <label>
        Resource alias
        <input name="alias" />
      </label>
      <label>
        Remaining tool budget
        <input
          required
          name="budget"
          type="number"
          min={0}
          max={20}
          defaultValue={1}
        />
      </label>
      <label className="check-field">
        <input type="checkbox" name="known" defaultChecked />
        Known synthetic resource
      </label>
      {check.error && <Failure error={check.error} />}
      {check.data && (
        <div role="status">
          <Badge state={check.data.decision} />
          <p>{check.data.reason_codes.join(", ")}</p>
        </div>
      )}
      <div className="form-actions">
        <button className="button button-primary" disabled={check.isPending}>
          Preview decision
        </button>
      </div>
    </form>
  );
}
