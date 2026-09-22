from uuid import uuid4

import pytest
from sqlalchemy import Connection, text

from database.connection import transaction
from database.events import (
    Lease,
    append_audit,
    claim,
    deliver_transactionally,
    enqueue,
    finish,
)
from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import Database

pytestmark = pytest.mark.integration


def test_audit_and_outbox_are_atomic_and_tamper_evident(database: Database) -> None:
    with sign_in_fixture(database, ("developer", "auditor")) as browser:
        engine = database.engines["control"]
        target = uuid4()
        event_id = uuid4()
        for rollback in (True, False):
            with engine.connect() as conn:
                tx = conn.begin()
                from database.connection import set_scope

                set_scope(conn, team_id=browser.team, actor_id=browser.actor)
                append_audit(
                    conn,
                    action="invocation.dispatch",
                    resource_type="invocation",
                    resource_id=target,
                    trace_id="1" * 32,
                )
                enqueue(
                    conn,
                    team=browser.team,
                    aggregate=target,
                    event_id=event_id,
                    kind="fixture.deliver",
                    payload={"reference": str(target)},
                )
                if rollback:
                    tx.rollback()
                else:
                    tx.commit()
            with database.engines["migration"].begin() as conn:
                assert conn.execute(
                    text(
                        "SELECT count(*) FROM agentops.audit_events WHERE resource_id=:id"
                    ),
                    {"id": target},
                ).scalar_one() == int(not rollback)
                assert conn.execute(
                    text("SELECT count(*) FROM agentops.outbox_events WHERE id=:id"),
                    {"id": event_id},
                ).scalar_one() == int(not rollback)

        with database.engines["audit_reader"].begin() as conn:
            assert (
                conn.exec_driver_sql("SELECT agentops.verify_audit()").scalar_one()
                is True
            )
        with database.engines["migration"].connect() as conn:
            tx = conn.begin()
            conn.exec_driver_sql(
                "ALTER TABLE agentops.audit_events DISABLE TRIGGER audit_events_immutable"
            )
            conn.execute(
                text(
                    "UPDATE agentops.audit_events SET outcome='tampered' WHERE resource_id=:id"
                ),
                {"id": target},
            )
            assert (
                conn.exec_driver_sql("SELECT agentops.verify_audit()").scalar_one()
                is False
            )
            tx.rollback()
        response = browser.client.get(
            "/api/v1/audit/events", params={"team_id": str(browser.team)}
        )
        assert response.status_code == 200, response.json()
        rows = response.json()["data"]
        assert [row["outcome"] for row in rows] == ["success"]
        with sign_in_fixture(database, ("auditor",)) as outsider:
            assert (
                outsider.client.get(
                    "/api/v1/audit/events", params={"team_id": str(browser.team)}
                ).status_code
                == 403
            )


def test_duplicate_delivery_and_stale_lease(database: Database) -> None:
    worker = database.engines["worker"]
    with sign_in_fixture(database, ("operator",)) as browser:
        event_id, target = uuid4(), uuid4()
        with transaction(
            database.engines["control"], team_id=browser.team, actor_id=browser.actor
        ) as conn:
            for _ in range(2):
                enqueue(
                    conn,
                    team=browser.team,
                    aggregate=target,
                    event_id=event_id,
                    kind="fixture.deliver",
                    payload={},
                )
        first = next(event for event in claim(worker, limit=50) if event.id == event_id)
        assert all(event.id != event_id for event in claim(worker, limit=50))

        calls: list[Lease] = []

        def deliver(conn: Connection, item: Lease) -> None:
            append_audit(
                conn,
                action="fixture.consume",
                resource_type="event",
                resource_id=item.id,
                trace_id="2" * 32,
            )
            calls.append(item)

        assert deliver_transactionally(worker, first, "fixture.consumer", deliver)
        assert not deliver_transactionally(worker, first, "fixture.consumer", deliver)
        with database.engines["migration"].begin() as conn:
            conn.execute(
                text(
                    "UPDATE agentops.outbox_events SET delivered_at=NULL WHERE id=:id"
                ),
                {"id": event_id},
            )
        duplicate = next(
            event for event in claim(worker, limit=50) if event.id == event_id
        )
        with transaction(worker) as conn:
            assert not finish(conn, first, success=True)
        assert not deliver_transactionally(
            worker, duplicate, "fixture.consumer", deliver
        )
        assert calls == [first]
