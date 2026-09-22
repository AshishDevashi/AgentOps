"""Synthetic browser session for testing real PostgreSQL authorizations."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from secrets import token_bytes, token_urlsafe
from uuid import UUID, uuid4

from agentops_api.auth import SESSION_COOKIE
from agentops_api.main import create_app
from agentops_api.oidc import Settings, token_digest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.integration.conftest import Database


@dataclass(frozen=True)
class Browser:
    client: TestClient
    settings: Settings
    team: UUID
    actor: UUID
    csrf: str

    def headers(self, key: UUID | None = None) -> dict[str, str]:
        return {
            "Origin": self.settings.origin,
            "X-CSRF-Token": self.csrf,
            "Idempotency-Key": str(key or uuid4()),
        }


@contextmanager
def sign_in_fixture(
    database: Database,
    roles: tuple[str, ...],
    *,
    team: UUID | None = None,
    opa_endpoint: str | None = None,
) -> Iterator[Browser]:
    actor, team_id = uuid4(), team or uuid4()
    session = token_urlsafe(32)
    settings = Settings(
        "http://127.0.0.1:1/test", "fixture", "https://127.0.0.1:8090", token_bytes(32)
    )
    with database.engines["migration"].begin() as conn:
        conn.execute(
            text(
                "INSERT INTO agentops.teams(id,organization_id,slug,name) "
                "SELECT :id,id,:slug,'Synthetic' FROM agentops.organizations ON CONFLICT (id) DO NOTHING"
            ),
            {"id": team_id, "slug": f"t-{team_id}"},
        )
        conn.execute(
            text(
                "INSERT INTO agentops.users(id,issuer,subject,display_name) VALUES (:id,'fixture',:subject,'Synthetic')"
            ),
            {"id": actor, "subject": str(actor)},
        )
        for role in roles:
            conn.execute(
                text(
                    "INSERT INTO agentops.memberships(team_id,user_id,role) VALUES (:team,:actor,:role)"
                ),
                {"team": team_id, "actor": actor, "role": role},
            )
        conn.execute(
            text(
                "INSERT INTO agentops.web_sessions(token_hash,user_id,expires_at) "
                "VALUES (:digest,:actor,statement_timestamp()+interval '5 minutes')"
            ),
            {"digest": token_digest(session), "actor": actor},
        )
    app = create_app(
        settings=settings,
        engine=database.engines["control"],
        opa_endpoint=opa_endpoint,
        audit_reader=database.engines["audit_reader"],
    )
    with TestClient(
        app, base_url=settings.origin, cookies={SESSION_COOKIE: session}
    ) as client:
        yield Browser(client, settings, team_id, actor, settings.bind("csrf", session))
