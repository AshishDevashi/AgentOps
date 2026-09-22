"""Install append-only audit and bounded outbox delivery."""

from pathlib import Path

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().execution_options(no_parameters=True).exec_driver_sql(
        Path(__file__).with_name("0006_events.sql").read_text(encoding="utf-8")
    )


def downgrade() -> None:
    op.execute("""
      DROP FUNCTION agentops.complete_outbox(uuid,uuid,boolean);
      DROP FUNCTION agentops.claim_outbox(integer,integer,uuid);
      DROP TABLE agentops.outbox_receipts;
      ALTER TABLE agentops.outbox_events DROP COLUMN failed_at, DROP COLUMN lease_token;
      ALTER TABLE agentops.outbox_events DROP CONSTRAINT outbox_team_id;
      REVOKE SELECT ON agentops.outbox_events FROM agentops_control;
      DROP FUNCTION agentops.append_audit(text,text,uuid,text,jsonb,text,uuid);
      DROP FUNCTION agentops.verify_audit();
      DROP FUNCTION agentops.hash_audit(agentops.audit_events);
      DROP TABLE agentops.audit_chain_head;
      GRANT INSERT ON agentops.audit_events TO agentops_audit_writer;
    """)
