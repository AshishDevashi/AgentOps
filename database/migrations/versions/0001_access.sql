CREATE FUNCTION agentops.scoped_team() RETURNS uuid
LANGUAGE sql STABLE SET search_path = pg_catalog AS $scope$
  SELECT nullif(current_setting('agentops.team_id', true), '')::uuid
$scope$;

CREATE FUNCTION agentops.scoped_actor() RETURNS uuid
LANGUAGE sql STABLE SET search_path = pg_catalog AS $scope$
  SELECT nullif(current_setting('agentops.actor_id', true), '')::uuid
$scope$;

CREATE FUNCTION agentops.is_active_member(team uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, agentops AS $member$
  SELECT EXISTS (
    SELECT FROM agentops.memberships m JOIN agentops.users u ON u.id = m.user_id
    WHERE m.team_id = team AND m.user_id = agentops.scoped_actor() AND m.active AND u.active
  )
$member$;

CREATE FUNCTION agentops.can_access_team(team uuid) RETURNS boolean
LANGUAGE sql STABLE SET search_path = pg_catalog, agentops AS $access$
  SELECT coalesce(team = agentops.scoped_team(), false) AND agentops.is_active_member(team)
$access$;

CREATE FUNCTION agentops.reject_mutation() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $immutable$
BEGIN
  RAISE EXCEPTION 'Historical rows in this table are immutable' USING ERRCODE = '55000';
END
$immutable$;

CREATE FUNCTION agentops.protect_terminal_execution() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $terminal$
BEGIN
  IF OLD.state IN ('SUCCEEDED','FAILED','CANCELLED','TIMED_OUT') THEN
    RAISE EXCEPTION 'Terminal executions are immutable' USING ERRCODE = '55000';
  END IF;
  RETURN NEW;
END
$terminal$;

CREATE TRIGGER agent_versions_immutable BEFORE UPDATE OR DELETE ON agentops.agent_versions
  FOR EACH ROW EXECUTE FUNCTION agentops.reject_mutation();
CREATE TRIGGER tool_versions_immutable BEFORE UPDATE OR DELETE ON agentops.tool_versions
  FOR EACH ROW EXECUTE FUNCTION agentops.reject_mutation();
CREATE TRIGGER policy_versions_immutable BEFORE UPDATE OR DELETE ON agentops.policy_versions
  FOR EACH ROW EXECUTE FUNCTION agentops.reject_mutation();
CREATE TRIGGER approval_decisions_immutable BEFORE UPDATE OR DELETE ON agentops.approval_decisions
  FOR EACH ROW EXECUTE FUNCTION agentops.reject_mutation();
CREATE TRIGGER audit_events_immutable BEFORE UPDATE OR DELETE ON agentops.audit_events
  FOR EACH ROW EXECUTE FUNCTION agentops.reject_mutation();
CREATE TRIGGER executions_protect_terminal BEFORE UPDATE ON agentops.executions
  FOR EACH ROW EXECUTE FUNCTION agentops.protect_terminal_execution();

DO $rls$
DECLARE
  relation text;
BEGIN
  FOREACH relation IN ARRAY ARRAY[
    'teams','memberships','identity_profiles','agents','agent_versions','policies',
    'policy_versions','executions','execution_steps','tool_invocations','approval_requests',
    'approval_decisions','audit_events','model_usage','outbox_events','idempotency_keys',
    'execution_events','runtime_sessions'
  ] LOOP
    EXECUTE format('ALTER TABLE agentops.%I ENABLE ROW LEVEL SECURITY', relation);
    EXECUTE format('ALTER TABLE agentops.%I FORCE ROW LEVEL SECURITY', relation);
    EXECUTE format(
      'CREATE POLICY migration_access ON agentops.%I TO agentops_migration USING (true) WITH CHECK (true)',
      relation
    );
    IF relation NOT IN ('teams', 'memberships') THEN
      EXECUTE format(
        'CREATE POLICY team_access ON agentops.%I TO agentops_control, agentops_audit_reader USING (agentops.can_access_team(team_id)) WITH CHECK (agentops.can_access_team(team_id))',
        relation
      );
      EXECUTE format(
        'CREATE POLICY service_scope ON agentops.%I TO agentops_worker, agentops_gateway, agentops_audit_writer USING (team_id = agentops.scoped_team()) WITH CHECK (team_id = agentops.scoped_team())',
        relation
      );
    END IF;
  END LOOP;
END
$rls$;

CREATE POLICY team_scope ON agentops.teams FOR SELECT TO agentops_control USING (agentops.can_access_team(id));
CREATE POLICY own_memberships ON agentops.memberships FOR SELECT TO agentops_control
  USING (user_id = agentops.scoped_actor());
CREATE POLICY scoped_memberships ON agentops.memberships FOR SELECT TO agentops_worker, agentops_gateway
  USING (team_id = agentops.scoped_team());

REVOKE ALL ON SCHEMA agentops FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA agentops FROM PUBLIC;
GRANT USAGE ON SCHEMA agentops TO agentops_control, agentops_worker, agentops_gateway,
  agentops_audit_writer, agentops_audit_reader;
GRANT EXECUTE ON FUNCTION agentops.scoped_team(), agentops.scoped_actor() TO agentops_control, agentops_worker, agentops_gateway,
  agentops_audit_writer, agentops_audit_reader;
GRANT EXECUTE ON FUNCTION agentops.can_access_team(uuid), agentops.is_active_member(uuid) TO agentops_control, agentops_audit_reader;

GRANT SELECT ON agentops.organizations, agentops.teams, agentops.users, agentops.memberships,
  agentops.environments, agentops.identity_profiles, agentops.agents, agentops.agent_versions,
  agentops.tools, agentops.tool_versions, agentops.policies, agentops.policy_versions,
  agentops.executions, agentops.execution_events, agentops.idempotency_keys, agentops.model_usage
  TO agentops_control;
GRANT INSERT ON agentops.agents, agentops.agent_versions, agentops.policies, agentops.policy_versions,
  agentops.executions, agentops.execution_events, agentops.idempotency_keys, agentops.outbox_events
  TO agentops_control;
GRANT UPDATE (current_version_id, enabled, updated_at, revision) ON agentops.agents TO agentops_control;
GRANT UPDATE (active_version_id, epoch, updated_at, revision) ON agentops.policies TO agentops_control;
GRANT UPDATE (state, updated_at, revision) ON agentops.executions TO agentops_control;
GRANT DELETE ON agentops.idempotency_keys TO agentops_control;

GRANT SELECT ON agentops.users, agentops.memberships, agentops.environments, agentops.identity_profiles,
  agentops.agents, agentops.agent_versions, agentops.tool_versions, agentops.policies, agentops.policy_versions,
  agentops.executions, agentops.execution_steps, agentops.execution_events, agentops.outbox_events,
  agentops.runtime_sessions, agentops.tool_invocations, agentops.model_usage TO agentops_worker;
GRANT INSERT ON agentops.execution_steps, agentops.execution_events, agentops.runtime_sessions,
  agentops.outbox_events TO agentops_worker;
GRANT UPDATE (state, updated_at, revision, result_redacted) ON agentops.executions TO agentops_worker;
GRANT UPDATE (state, revision, updated_at, redacted_payload) ON agentops.execution_steps TO agentops_worker;
GRANT UPDATE (revoked_at) ON agentops.runtime_sessions TO agentops_worker;
GRANT UPDATE (lease_until, attempts, available_at, delivered_at) ON agentops.outbox_events TO agentops_worker;

GRANT SELECT ON agentops.users, agentops.memberships, agentops.environments, agentops.identity_profiles,
  agentops.agents, agentops.agent_versions, agentops.tools, agentops.tool_versions,
  agentops.policies, agentops.policy_versions, agentops.executions, agentops.model_usage,
  agentops.runtime_sessions TO agentops_gateway;
GRANT INSERT ON agentops.model_usage TO agentops_gateway;
GRANT UPDATE (input_tokens, output_tokens, estimated_cost_microusd, status, updated_at, revision)
  ON agentops.model_usage TO agentops_gateway;

GRANT INSERT ON agentops.audit_events TO agentops_audit_writer;
GRANT SELECT ON agentops.audit_events TO agentops_audit_reader;
