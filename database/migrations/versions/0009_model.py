"""Reserve model usage under the execution lock before contacting a provider."""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      CREATE POLICY turn_result_gateway ON agentops.turn_results FOR SELECT TO agentops_gateway
        USING (team_id=agentops.scoped_team());
      GRANT SELECT ON agentops.turn_results TO agentops_gateway;

      CREATE FUNCTION agentops.reserve_model_usage(turn_id uuid, capability bytea,
        input_ceiling integer, requested_output integer)
      RETURNS TABLE(reservation uuid, maximum_output integer)
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $reservation$
      DECLARE
        runtime agentops.runtime_sessions;
        run agentops.executions;
        prior bigint;
        attempt_number integer;
        allowed integer;
        config jsonb;
      BEGIN
        IF input_ceiling NOT BETWEEN 1 AND 16000 OR requested_output NOT BETWEEN 1 AND 1024 THEN
          RETURN;
        END IF;
        SELECT * INTO runtime FROM agentops.runner_session(turn_id,capability);
        IF NOT FOUND THEN RETURN; END IF;
        SELECT * INTO run FROM agentops.executions e WHERE e.id=runtime.execution_id
          AND e.team_id=runtime.team_id FOR UPDATE;
        IF NOT FOUND OR NOT EXISTS (SELECT FROM agentops.runner_session(turn_id,capability))
          OR runtime.turn>(run.limits->>'maxModelTurns')::int THEN RETURN; END IF;
        IF EXISTS (SELECT FROM agentops.model_usage u WHERE u.execution_id=run.id AND u.turn=runtime.turn
                   AND u.status IN ('reserved','succeeded','unknown')) THEN RETURN; END IF;
        SELECT coalesce(max(u.attempt),0)+1 INTO attempt_number FROM agentops.model_usage u
          WHERE u.execution_id=run.id AND u.turn=runtime.turn;
        IF attempt_number>2 THEN RETURN; END IF;
        SELECT coalesce(sum(u.input_tokens+u.output_tokens),0) INTO prior FROM agentops.model_usage u
          WHERE u.execution_id=run.id;
        allowed := least(requested_output,(run.limits->>'maxTotalTokens')::int-prior-input_ceiling);
        IF allowed<1 THEN RETURN; END IF;
        SELECT v.manifest->'spec'->'model' INTO config FROM agentops.agent_versions v
          WHERE v.team_id=run.team_id AND v.id=run.agent_version_id;
        IF config IS NULL THEN RETURN; END IF;
        INSERT INTO agentops.model_usage(team_id,execution_id,turn,attempt,provider,model,
          input_tokens,output_tokens,estimated_cost_microusd,status)
          VALUES (run.team_id,run.id,runtime.turn,attempt_number,config->>'provider',config->>'model',
          input_ceiling,allowed,0,'reserved') RETURNING id INTO reservation;
        maximum_output := allowed;
        RETURN NEXT;
      END
      $reservation$;
      REVOKE ALL ON FUNCTION agentops.reserve_model_usage(uuid,bytea,integer,integer) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.reserve_model_usage(uuid,bytea,integer,integer)
        TO agentops_gateway;
    """)


def downgrade() -> None:
    op.execute("""
      DROP FUNCTION agentops.reserve_model_usage(uuid,bytea,integer,integer);
      REVOKE SELECT ON agentops.turn_results FROM agentops_gateway;
      DROP POLICY turn_result_gateway ON agentops.turn_results;
    """)
