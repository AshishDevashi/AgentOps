CREATE SCHEMA agentops AUTHORIZATION agentops_migration;

CREATE DOMAIN agentops.slug AS text
  CHECK (length(VALUE) <= 63 AND VALUE ~ '^[a-z0-9]([a-z0-9-]*[a-z0-9])?$');
CREATE DOMAIN agentops.digest AS bytea CHECK (octet_length(VALUE) = 32);
CREATE DOMAIN agentops.json_object AS jsonb CHECK (jsonb_typeof(VALUE) = 'object');
CREATE TYPE agentops.membership_role AS ENUM ('viewer','developer','operator','approver','auditor','admin');
CREATE TYPE agentops.execution_state AS ENUM (
  'QUEUED','RUNNING','WAITING_APPROVAL','CANCELLING','CANCELLED',
  'SUCCEEDED','FAILED','TIMED_OUT','NEEDS_RECONCILIATION'
);
CREATE TYPE agentops.invocation_state AS ENUM (
  'PROPOSED','DENIED','WAITING_APPROVAL','AUTHORIZED','DISPATCHING','SUCCEEDED','FAILED','UNKNOWN'
);
CREATE TYPE agentops.approval_state AS ENUM (
  'PENDING','APPROVED','REJECTED','EXPIRED','INVALIDATED','CONSUMED'
);

CREATE TABLE agentops.organizations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  slug agentops.slug NOT NULL UNIQUE,
  name text NOT NULL
);
CREATE UNIQUE INDEX one_organization ON agentops.organizations ((true));
INSERT INTO agentops.organizations (slug, name) VALUES ('agentops', 'AgentOps');

CREATE TABLE agentops.teams (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  organization_id uuid NOT NULL REFERENCES agentops.organizations ON DELETE RESTRICT,
  slug agentops.slug NOT NULL,
  name text NOT NULL,
  UNIQUE (organization_id, slug)
);

CREATE TABLE agentops.users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  issuer text NOT NULL,
  subject text NOT NULL,
  display_name text NOT NULL,
  active boolean NOT NULL DEFAULT true,
  UNIQUE (issuer, subject)
);

CREATE TABLE agentops.memberships (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  team_id uuid NOT NULL REFERENCES agentops.teams ON DELETE RESTRICT,
  user_id uuid NOT NULL REFERENCES agentops.users ON DELETE RESTRICT,
  role agentops.membership_role NOT NULL,
  active boolean NOT NULL DEFAULT true,
  UNIQUE (team_id, user_id, role)
);
CREATE INDEX memberships_user_team ON agentops.memberships (user_id, team_id);

CREATE TABLE agentops.environments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  slug agentops.slug NOT NULL UNIQUE,
  account_id text NOT NULL CHECK (account_id ~ '^[0-9]{12}$'),
  region text NOT NULL CHECK (region ~ '^[a-z]{2}(-[a-z]+)+-[0-9]+$'),
  enabled boolean NOT NULL DEFAULT true,
  sandbox boolean NOT NULL DEFAULT false
);

CREATE TABLE agentops.identity_profiles (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
  team_id uuid NOT NULL REFERENCES agentops.teams ON DELETE RESTRICT,
  environment_id uuid NOT NULL REFERENCES agentops.environments ON DELETE RESTRICT,
  role_alias agentops.slug NOT NULL,
  tool_allowlist jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(tool_allowlist) = 'array'),
  enabled boolean NOT NULL DEFAULT true,
  UNIQUE (team_id, environment_id, role_alias),
  UNIQUE (team_id, environment_id, id),
  UNIQUE (team_id, id)
);
CREATE INDEX identity_profiles_environment ON agentops.identity_profiles (environment_id);

CREATE TABLE agentops.agents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
  team_id uuid NOT NULL REFERENCES agentops.teams ON DELETE RESTRICT,
  slug agentops.slug NOT NULL,
  name text NOT NULL,
  enabled boolean NOT NULL DEFAULT true,
  current_version_id uuid,
  UNIQUE (team_id, slug),
  UNIQUE (team_id, id)
);

CREATE TABLE agentops.agent_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  team_id uuid NOT NULL,
  agent_id uuid NOT NULL,
  version integer NOT NULL CHECK (version > 0),
  manifest agentops.json_object NOT NULL,
  digest agentops.digest NOT NULL,
  publisher_id uuid NOT NULL REFERENCES agentops.users ON DELETE RESTRICT,
  FOREIGN KEY (team_id, agent_id) REFERENCES agentops.agents (team_id, id) ON DELETE RESTRICT,
  UNIQUE (agent_id, version),
  UNIQUE (team_id, id),
  UNIQUE (team_id, agent_id, id)
);
CREATE INDEX agent_versions_publisher ON agentops.agent_versions (publisher_id);
ALTER TABLE agentops.agents ADD FOREIGN KEY (team_id, id, current_version_id)
  REFERENCES agentops.agent_versions (team_id, agent_id, id) ON DELETE RESTRICT;

CREATE TABLE agentops.tools (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
  slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9_]+(\.[a-z0-9_]+)+$'),
  enabled boolean NOT NULL DEFAULT true
);

CREATE TABLE agentops.tool_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  tool_id uuid NOT NULL REFERENCES agentops.tools ON DELETE RESTRICT,
  version integer NOT NULL CHECK (version > 0),
  input_schema agentops.json_object NOT NULL,
  output_schema agentops.json_object NOT NULL,
  adapter_key text NOT NULL,
  risk text NOT NULL CHECK (risk IN ('low','medium','high','critical')),
  digest agentops.digest NOT NULL,
  UNIQUE (tool_id, version)
);

CREATE TABLE agentops.policies (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
  team_id uuid NOT NULL REFERENCES agentops.teams ON DELETE RESTRICT,
  slug agentops.slug NOT NULL,
  active_version_id uuid,
  epoch bigint NOT NULL DEFAULT 0 CHECK (epoch >= 0),
  UNIQUE (team_id, slug),
  UNIQUE (team_id, id)
);

CREATE TABLE agentops.policy_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  team_id uuid NOT NULL,
  policy_id uuid NOT NULL,
  version integer NOT NULL CHECK (version > 0),
  bundle_digest agentops.digest NOT NULL,
  rules agentops.json_object NOT NULL,
  publisher_id uuid NOT NULL REFERENCES agentops.users ON DELETE RESTRICT,
  FOREIGN KEY (team_id, policy_id) REFERENCES agentops.policies (team_id, id) ON DELETE RESTRICT,
  UNIQUE (policy_id, version),
  UNIQUE (team_id, id),
  UNIQUE (team_id, policy_id, id)
);
CREATE INDEX policy_versions_publisher ON agentops.policy_versions (publisher_id);
ALTER TABLE agentops.policies ADD FOREIGN KEY (team_id, id, active_version_id)
  REFERENCES agentops.policy_versions (team_id, policy_id, id) ON DELETE RESTRICT;

CREATE TABLE agentops.executions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
  team_id uuid NOT NULL,
  agent_version_id uuid NOT NULL,
  requester_id uuid NOT NULL REFERENCES agentops.users ON DELETE RESTRICT,
  environment_id uuid NOT NULL,
  identity_profile_id uuid NOT NULL,
  policy_version_id uuid NOT NULL,
  policy_epoch bigint NOT NULL CHECK (policy_epoch > 0),
  state agentops.execution_state NOT NULL DEFAULT 'QUEUED',
  deadline_at timestamptz NOT NULL CHECK (deadline_at > created_at),
  limits agentops.json_object NOT NULL,
  task_redacted text NOT NULL CHECK (octet_length(task_redacted) <= 16384),
  result_redacted text,
  trace_id text NOT NULL CHECK (trace_id ~ '^[0-9a-f]{32}$'),
  FOREIGN KEY (team_id, agent_version_id) REFERENCES agentops.agent_versions (team_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (team_id, environment_id, identity_profile_id)
    REFERENCES agentops.identity_profiles (team_id, environment_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (team_id, policy_version_id) REFERENCES agentops.policy_versions (team_id, id) ON DELETE RESTRICT,
  UNIQUE (team_id, id)
);
CREATE INDEX executions_team_created ON agentops.executions (team_id, created_at DESC, id DESC);
CREATE INDEX executions_state_deadline ON agentops.executions (state, deadline_at);
CREATE INDEX executions_agent_version ON agentops.executions (team_id, agent_version_id);
CREATE INDEX executions_requester ON agentops.executions (requester_id);
CREATE INDEX executions_profile ON agentops.executions (team_id, environment_id, identity_profile_id);
CREATE INDEX executions_policy_version ON agentops.executions (team_id, policy_version_id);

CREATE TABLE agentops.execution_steps (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
  team_id uuid NOT NULL,
  execution_id uuid NOT NULL,
  ordinal integer NOT NULL CHECK (ordinal > 0),
  kind text NOT NULL,
  state text NOT NULL,
  redacted_payload agentops.json_object NOT NULL,
  FOREIGN KEY (team_id, execution_id) REFERENCES agentops.executions (team_id, id) ON DELETE RESTRICT,
  UNIQUE (execution_id, ordinal)
);
CREATE INDEX execution_steps_execution ON agentops.execution_steps (team_id, execution_id);

CREATE TABLE agentops.tool_invocations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
  team_id uuid NOT NULL,
  execution_id uuid NOT NULL,
  tool_version_id uuid NOT NULL REFERENCES agentops.tool_versions ON DELETE RESTRICT,
  ordinal integer NOT NULL CHECK (ordinal > 0),
  args_redacted agentops.json_object NOT NULL,
  args_ciphertext bytea NOT NULL CHECK (octet_length(args_ciphertext) > 0),
  digest agentops.digest NOT NULL,
  state agentops.invocation_state NOT NULL DEFAULT 'PROPOSED',
  dispatch_started_at timestamptz,
  outcome_redacted agentops.json_object,
  FOREIGN KEY (team_id, execution_id) REFERENCES agentops.executions (team_id, id) ON DELETE RESTRICT,
  UNIQUE (execution_id, ordinal),
  UNIQUE (team_id, id),
  UNIQUE (team_id, id, digest)
);
CREATE INDEX invocations_execution ON agentops.tool_invocations (team_id, execution_id);
CREATE INDEX invocations_tool_version ON agentops.tool_invocations (tool_version_id);
CREATE INDEX invocations_state ON agentops.tool_invocations (state);

CREATE TABLE agentops.approval_requests (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
  team_id uuid NOT NULL,
  invocation_id uuid NOT NULL UNIQUE,
  digest agentops.digest NOT NULL,
  expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
  state agentops.approval_state NOT NULL DEFAULT 'PENDING',
  FOREIGN KEY (team_id, invocation_id, digest)
    REFERENCES agentops.tool_invocations (team_id, id, digest) ON DELETE RESTRICT,
  UNIQUE (team_id, id)
);
CREATE INDEX approval_requests_state_expiry ON agentops.approval_requests (state, expires_at);

CREATE TABLE agentops.approval_decisions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  team_id uuid NOT NULL,
  approval_id uuid NOT NULL UNIQUE,
  approver_id uuid NOT NULL REFERENCES agentops.users ON DELETE RESTRICT,
  decision text NOT NULL CHECK (decision IN ('approve','reject')),
  reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 1000),
  decided_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  FOREIGN KEY (team_id, approval_id) REFERENCES agentops.approval_requests (team_id, id) ON DELETE RESTRICT
);
CREATE INDEX approval_decisions_approver ON agentops.approval_decisions (approver_id);

CREATE TABLE agentops.audit_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  team_id uuid REFERENCES agentops.teams ON DELETE RESTRICT,
  actor_type text NOT NULL,
  actor_id text NOT NULL,
  action text NOT NULL,
  resource_type text NOT NULL,
  resource_id uuid NOT NULL,
  execution_id uuid,
  outcome text NOT NULL,
  metadata_redacted agentops.json_object NOT NULL DEFAULT '{}',
  trace_id text NOT NULL CHECK (trace_id ~ '^[0-9a-f]{32}$'),
  sequence bigint NOT NULL UNIQUE CHECK (sequence > 0),
  previous_hash agentops.digest NOT NULL,
  event_hash agentops.digest NOT NULL,
  CHECK (execution_id IS NULL OR team_id IS NOT NULL),
  FOREIGN KEY (team_id, execution_id) REFERENCES agentops.executions (team_id, id) ON DELETE RESTRICT
);
CREATE INDEX audit_team_created ON agentops.audit_events (team_id, created_at DESC, id DESC);
CREATE INDEX audit_execution ON agentops.audit_events (execution_id);

CREATE TABLE agentops.model_usage (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
  team_id uuid NOT NULL,
  execution_id uuid NOT NULL,
  turn integer NOT NULL CHECK (turn > 0),
  attempt integer NOT NULL CHECK (attempt > 0),
  provider text NOT NULL CHECK (provider IN ('fake','openai_compatible','bedrock')),
  model text NOT NULL,
  input_tokens integer NOT NULL CHECK (input_tokens >= 0),
  output_tokens integer NOT NULL CHECK (output_tokens >= 0),
  estimated_cost_microusd bigint NOT NULL CHECK (estimated_cost_microusd >= 0),
  status text NOT NULL CHECK (status IN ('reserved','succeeded','unknown','failed')),
  FOREIGN KEY (team_id, execution_id) REFERENCES agentops.executions (team_id, id) ON DELETE RESTRICT,
  UNIQUE (execution_id, turn, attempt)
);
CREATE INDEX usage_execution ON agentops.model_usage (team_id, execution_id);

CREATE TABLE agentops.outbox_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  team_id uuid NOT NULL REFERENCES agentops.teams ON DELETE RESTRICT,
  aggregate_id uuid NOT NULL,
  kind text NOT NULL,
  payload agentops.json_object NOT NULL,
  available_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  delivered_at timestamptz,
  lease_until timestamptz
);
CREATE INDEX outbox_pending ON agentops.outbox_events (available_at, id) WHERE delivered_at IS NULL;
CREATE INDEX outbox_team ON agentops.outbox_events (team_id);

CREATE TABLE agentops.idempotency_keys (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  team_id uuid NOT NULL REFERENCES agentops.teams ON DELETE RESTRICT,
  actor_id uuid NOT NULL REFERENCES agentops.users ON DELETE RESTRICT,
  route text NOT NULL,
  key uuid NOT NULL,
  request_digest agentops.digest NOT NULL,
  response_ref uuid NOT NULL,
  expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
  UNIQUE (team_id, actor_id, route, key)
);
CREATE INDEX idempotency_actor ON agentops.idempotency_keys (actor_id);
CREATE INDEX idempotency_expiry ON agentops.idempotency_keys (expires_at);

CREATE TABLE agentops.execution_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  team_id uuid NOT NULL,
  execution_id uuid NOT NULL,
  seq bigint NOT NULL CHECK (seq > 0),
  kind text NOT NULL CHECK (kind IN ('execution.state','tool.decision','approval.updated','execution.result')),
  payload_redacted agentops.json_object NOT NULL,
  FOREIGN KEY (team_id, execution_id) REFERENCES agentops.executions (team_id, id) ON DELETE RESTRICT,
  UNIQUE (execution_id, seq)
);
CREATE INDEX execution_events_execution ON agentops.execution_events (team_id, execution_id, seq);

CREATE TABLE agentops.runtime_sessions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  team_id uuid NOT NULL,
  execution_id uuid NOT NULL,
  turn integer NOT NULL CHECK (turn > 0),
  token_hash agentops.digest NOT NULL UNIQUE,
  audience text NOT NULL,
  expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
  revoked_at timestamptz,
  FOREIGN KEY (team_id, execution_id) REFERENCES agentops.executions (team_id, id) ON DELETE RESTRICT
);
CREATE INDEX runtime_sessions_execution ON agentops.runtime_sessions (team_id, execution_id);
CREATE INDEX runtime_sessions_expiry ON agentops.runtime_sessions (expires_at);
