from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from database.connection import transaction
from tests.integration.conftest import Database

pytestmark = pytest.mark.integration


@dataclass(frozen=True)
class TenantData:
    team_a: UUID
    team_b: UUID
    actor_a: UUID
    actor_b: UUID
    agent_a: UUID
    agent_b: UUID


@pytest.fixture(scope="module")
def tenant_data(database: Database) -> TenantData:
    data = TenantData(*(uuid4() for _ in range(6)))
    with database.engines["migration"].begin() as conn:
        for team, actor, agent in [
            (data.team_a, data.actor_a, data.agent_a),
            (data.team_b, data.actor_b, data.agent_b),
        ]:
            conn.execute(
                text(
                    "INSERT INTO agentops.teams(id, organization_id, slug, name) "
                    "SELECT :team, id, CAST(:slug AS text), CAST(:slug AS text) FROM agentops.organizations"
                ),
                {"team": team, "slug": f"test-{team}"},
            )
            conn.execute(
                text(
                    "INSERT INTO agentops.users(id, issuer, subject, display_name) "
                    "VALUES (:actor, 'integration', :subject, 'Fixture')"
                ),
                {"actor": actor, "subject": str(actor)},
            )
            conn.execute(
                text(
                    "INSERT INTO agentops.memberships(team_id,user_id,role) VALUES (:team,:actor,'viewer')"
                ),
                {"team": team, "actor": actor},
            )
            conn.execute(
                text(
                    "INSERT INTO agentops.agents (id,team_id,slug,name) VALUES (:agent,:team,'fixture','Fixture')"
                ),
                {"agent": agent, "team": team},
            )
    return data


def test_clean_upgrade_and_rollback(database: Database) -> None:
    assert database.migrated_from_empty and database.round_trip
    with database.engines["migration"].begin() as conn:
        assert (
            conn.exec_driver_sql(
                "SELECT count(*) FROM agentops.organizations"
            ).scalar_one()
            == 1
        )
        assert (
            conn.exec_driver_sql(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema='agentops'"
            ).scalar_one()
            >= 23
        )


def test_scope_and_pool_reset(database: Database, tenant_data: TenantData) -> None:
    d = tenant_data
    engine = database.engines["control"]
    with transaction(engine, team_id=d.team_a, actor_id=d.actor_a) as conn:
        pid = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
        assert conn.exec_driver_sql(
            "SELECT id FROM agentops.agents"
        ).scalars().all() == [d.agent_a]
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() == pid
        assert conn.exec_driver_sql("SELECT id FROM agentops.agents").first() is None
    with transaction(engine, team_id=d.team_b, actor_id=d.actor_a) as conn:
        assert conn.exec_driver_sql("SELECT id FROM agentops.agents").first() is None
    with transaction(engine, team_id=d.team_b, actor_id=d.actor_b) as conn:
        assert conn.exec_driver_sql(
            "SELECT id FROM agentops.agents"
        ).scalars().all() == [d.agent_b]


def test_cross_team_write_and_foreign_key_denied(
    database: Database, tenant_data: TenantData
) -> None:
    d = tenant_data
    with pytest.raises(DBAPIError, match="row-level security"):
        with transaction(
            database.engines["control"], team_id=d.team_a, actor_id=d.actor_a
        ) as conn:
            conn.execute(
                text(
                    "INSERT INTO agentops.agents (team_id,slug,name) VALUES (:team,'blocked','Blocked')"
                ),
                {"team": d.team_b},
            )
    stmt = text(
        "INSERT INTO agentops.agent_versions(team_id, agent_id, version, manifest, digest, publisher_id) "
        "VALUES (:team,:agent,1,'{}',:digest,:actor)"
    )
    with pytest.raises(DBAPIError, match="foreign key"):
        with transaction(
            database.engines["control"], team_id=d.team_a, actor_id=d.actor_a
        ) as conn:
            conn.execute(
                stmt,
                {
                    "team": d.team_a,
                    "agent": d.agent_b,
                    "digest": bytes(32),
                    "actor": d.actor_a,
                },
            )


def test_runtime_has_no_ddl_or_role_escalation(database: Database) -> None:
    for role in ("control", "worker", "gateway", "audit_reader", "audit_writer"):
        with database.engines[role].begin() as conn:
            assert (
                conn.exec_driver_sql(
                    "SELECT rolsuper OR rolbypassrls OR rolcreaterole FROM pg_roles WHERE rolname=current_user"
                ).scalar_one()
                is False
            )
        with pytest.raises(DBAPIError, match="permission denied"):
            with database.engines[role].begin() as conn:
                conn.exec_driver_sql("SET ROLE agentops_migration")
        with pytest.raises(DBAPIError, match="permission denied"):
            with database.engines[role].begin() as conn:
                conn.exec_driver_sql("CREATE TABLE agentops.forbidden(id uuid)")


def test_audit_writer_is_append_only(
    database: Database, tenant_data: TenantData
) -> None:
    d = tenant_data
    with transaction(database.engines["audit_writer"], team_id=d.team_a) as conn:
        conn.execute(
            text(
                "INSERT INTO agentops.audit_events(team_id,actor_type,actor_id,action,resource_type,"
                "resource_id,outcome,trace_id,sequence,previous_hash,event_hash) "
                "VALUES (:team,'system','fixture','validate','agent',:resource,'ok',:trace,1,:digest,:digest)"
            ),
            {
                "team": d.team_a,
                "resource": d.agent_a,
                "trace": "0" * 32,
                "digest": bytes(32),
            },
        )
    for statement in (
        "UPDATE agentops.audit_events SET outcome='tampered'",
        "DELETE FROM agentops.audit_events",
        "TRUNCATE agentops.audit_events",
        "SELECT * FROM agentops.audit_events",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            with transaction(
                database.engines["audit_writer"], team_id=d.team_a
            ) as conn:
                conn.exec_driver_sql(statement)
    with transaction(
        database.engines["audit_reader"], team_id=d.team_a, actor_id=d.actor_a
    ) as conn:
        assert (
            conn.exec_driver_sql(
                "SELECT outcome FROM agentops.audit_events"
            ).scalar_one()
            == "ok"
        )
    with transaction(
        database.engines["audit_reader"], team_id=d.team_a, actor_id=d.actor_b
    ) as conn:
        assert (
            conn.exec_driver_sql("SELECT id FROM agentops.audit_events").first() is None
        )
