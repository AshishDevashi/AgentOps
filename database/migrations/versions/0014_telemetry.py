"""Record trace links and expose aggregate operational gauges."""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE agentops.executions ADD COLUMN trace_parent text
        CHECK (trace_parent ~ '^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$');
      CREATE FUNCTION agentops.telemetry_snapshot()
      RETURNS TABLE(active_executions bigint, approvals_pending bigint, approvals_expiring bigint,
        outbox_lag_seconds double precision, unknown_invocations bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $stats$
        SELECT
          (SELECT count(*) FROM agentops.executions WHERE state IN ('QUEUED','RUNNING','WAITING_APPROVAL','CANCELLING')),
          (SELECT count(*) FROM agentops.approval_requests WHERE state='PENDING' AND expires_at>statement_timestamp()),
          (SELECT count(*) FROM agentops.approval_requests WHERE state='PENDING'
             AND expires_at BETWEEN statement_timestamp() AND statement_timestamp()+interval '1 minute'),
          (SELECT greatest(0,coalesce(extract(epoch FROM statement_timestamp()-min(created_at)),0))::float
             FROM agentops.outbox_events WHERE delivered_at IS NULL),
          (SELECT count(*) FROM agentops.tool_invocations i WHERE state='UNKNOWN'
             AND NOT EXISTS (SELECT FROM agentops.invocation_reconciliations r WHERE r.invocation_id=i.id))
      $stats$;
      REVOKE ALL ON FUNCTION agentops.telemetry_snapshot() FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION agentops.telemetry_snapshot() TO agentops_control;
    """)


def downgrade() -> None:
    op.execute("""
      DROP FUNCTION agentops.telemetry_snapshot();
      ALTER TABLE agentops.executions DROP COLUMN trace_parent;
    """)
