from pathlib import Path
from subprocess import run
from time import monotonic
from uuid import UUID

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import Connection, text
from sqlalchemy.exc import ProgrammingError

from scripts.audit_archive import PSS, ZERO_HASH, seal, snapshot, verify
from scripts.local_compose import ROOT
from tests.integration.browser import sign_in_fixture
from tests.integration.conftest import Database, database_project
from tests.integration.test_execution_api import ready_submission

pytestmark = pytest.mark.integration


def persisted(connection: Connection, execution: UUID) -> tuple[object, ...]:
    return tuple(
        connection.execute(
            text("""
              SELECT e.id,e.state,e.revision,e.trace_id,a.agentops_alembic_version,
                (SELECT count(*) FROM agentops.audit_events WHERE execution_id=e.id) AS audit_rows,
                (SELECT count(*) FROM agentops.outbox_events WHERE aggregate_id=e.id) AS outbox_rows
              FROM agentops.executions e CROSS JOIN (
                SELECT version_num AS agentops_alembic_version FROM public.agentops_alembic_version
              ) a WHERE e.id=:id
            """),
            {"id": execution},
        ).one()
    )


def test_signed_checkpoint_and_isolated_backup_restore(
    database: Database, tmp_path: Path
) -> None:
    with sign_in_fixture(database, ("operator", "developer", "admin")) as browser:
        response = browser.client.post(
            "/api/v1/executions",
            headers=browser.headers(),
            json=ready_submission(database, browser),
        )
        assert response.status_code == 202
        execution = UUID(response.json()["id"])
    archive_db = database.engines["archive"]
    with pytest.raises(ProgrammingError):
        with archive_db.begin() as connection:
            connection.exec_driver_sql("SELECT * FROM agentops.audit_events")
    with pytest.raises(ProgrammingError):
        with database.engines["audit_reader"].begin() as connection:
            connection.exec_driver_sql("SELECT * FROM agentops.audit_archive_chunk(0)")
    events = snapshot(archive_db, 0, ZERO_HASH)
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    artifact = seal(events, lambda payload: private.sign(payload, PSS, hashes.SHA256()))
    checkpoint = verify(artifact, private.public_key())
    assert checkpoint["first_sequence"] == 1
    with pytest.raises(InvalidSignature):
        verify(
            artifact,
            rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key(),
        )
    header, _, body = artifact.partition(b"\n")
    with pytest.raises(ValueError):
        verify(header + b"\n" + body[:-6], private.public_key())
    with database.engines["migration"].begin() as connection:
        expected = persisted(connection, execution)

    backup_started = monotonic()
    arguments = ("exec", "-T", "--env", "PGPASSWORD=local-postgres-only", "postgres")
    dump = database.compose.run(
        *arguments,
        "pg_dump",
        "-h",
        "127.0.0.1",
        "-U",
        "postgres",
        "-d",
        "agentops",
        "--format=plain",
        "--clean",
        "--if-exists",
        capture=True,
    ).stdout
    backup = tmp_path / "backup.sql"
    backup.write_text(dump)
    backed_up = monotonic()
    with database_project() as recovery:
        started = monotonic()
        with backup.open() as source:
            run(
                [
                    *recovery.compose.argv,
                    *arguments,
                    "psql",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "postgres",
                    "-d",
                    "agentops",
                    "-X",
                    "--single-transaction",
                    "--set",
                    "ON_ERROR_STOP=1",
                ],
                cwd=ROOT,
                env=recovery.compose.env,
                stdin=source,
                capture_output=True,
                check=True,
                timeout=45,
            )
        assert snapshot(recovery.engines["archive"], 0, ZERO_HASH) == events
        with recovery.engines["migration"].begin() as connection:
            assert persisted(connection, execution) == expected
        recovered = monotonic()
    print(
        f"Backup {backed_up - backup_started:.3f}s, restore and verify {recovered - started:.3f}s, preserved sequence {checkpoint['last_sequence']}, synthetic committed record gap 0."
    )
