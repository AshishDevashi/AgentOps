"""Resolve agent publication references and support immutable idempotency responses."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE agentops.agent_versions
        ADD COLUMN identity_profile_id uuid,
        ADD COLUMN environment_id uuid,
        ADD COLUMN policy_id uuid,
        ADD CONSTRAINT agent_version_profile_fk FOREIGN KEY (team_id, environment_id, identity_profile_id)
          REFERENCES agentops.identity_profiles (team_id, environment_id, id) ON DELETE RESTRICT,
        ADD CONSTRAINT agent_version_policy_fk FOREIGN KEY (team_id, policy_id)
          REFERENCES agentops.policies (team_id, id) ON DELETE RESTRICT,
        ADD CONSTRAINT agent_version_refs_present CHECK (
          num_nonnulls(identity_profile_id, environment_id, policy_id) IN (0, 3)
        );
      CREATE INDEX agent_versions_profile ON agentops.agent_versions (team_id, environment_id, identity_profile_id);
      CREATE INDEX agent_versions_policy ON agentops.agent_versions (team_id, policy_id);
      ALTER TABLE agentops.idempotency_keys ADD COLUMN response_body agentops.json_object;

      CREATE FUNCTION agentops.locate_agent(resource uuid) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, agentops AS $locate$
        SELECT a.team_id FROM agentops.agents a
        WHERE a.id = resource AND agentops.is_active_member(a.team_id)
      $locate$;
      REVOKE ALL ON FUNCTION agentops.locate_agent(uuid) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.locate_agent(uuid) TO agentops_control;
    """)


def downgrade() -> None:
    op.execute("""
      DROP FUNCTION agentops.locate_agent(uuid);
      ALTER TABLE agentops.idempotency_keys DROP COLUMN response_body;
      ALTER TABLE agentops.agent_versions DROP COLUMN policy_id,
        DROP COLUMN environment_id, DROP COLUMN identity_profile_id;
    """)
