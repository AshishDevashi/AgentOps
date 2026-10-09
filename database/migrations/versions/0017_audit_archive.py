"""Expose a bounded redacted audit snapshot exclusively to the archive reader."""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      GRANT USAGE ON SCHEMA agentops TO agentops_archive;
      GRANT EXECUTE ON FUNCTION agentops.verify_audit() TO agentops_archive;

      CREATE FUNCTION agentops.audit_archive_chunk(after_sequence bigint)
      RETURNS TABLE(event jsonb) LANGUAGE sql STABLE SECURITY DEFINER
      SET search_path=pg_catalog,agentops SET timezone='UTC' SET bytea_output='hex'
      AS $archive$
        SELECT to_jsonb(a) FROM agentops.audit_events a
        WHERE a.sequence>after_sequence AND after_sequence>=0
        ORDER BY a.sequence LIMIT 2048
      $archive$;
      REVOKE ALL ON FUNCTION agentops.audit_archive_chunk(bigint) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.audit_archive_chunk(bigint) TO agentops_archive;
    """)


def downgrade() -> None:
    op.execute("""
      DROP FUNCTION agentops.audit_archive_chunk(bigint);
      REVOKE EXECUTE ON FUNCTION agentops.verify_audit() FROM agentops_archive;
      REVOKE USAGE ON SCHEMA agentops FROM agentops_archive;
    """)
