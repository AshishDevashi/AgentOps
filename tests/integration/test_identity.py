from html.parser import HTMLParser
from http.cookiejar import DefaultCookiePolicy
from secrets import token_bytes
from urllib.parse import urljoin, urlsplit
from uuid import UUID

import httpx
import pytest
from agentops_api.auth import SESSION_COOKIE, Principal, require_team
from agentops_api.main import create_app
from agentops_api.oidc import Settings
from agentops_api.problems import Problem
from fastapi.testclient import TestClient
from sqlalchemy import text

from database.connection import transaction
from scripts.seed_local_identity import TEAMS, seed
from tests.integration.conftest import Database

pytestmark = pytest.mark.integration
ORIGIN = "https://127.0.0.1:8090"


class LoginForm(HTMLParser):
    action: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "form" and attributes.get("id") == "kc-form-login":
            self.action = attributes.get("action")


@pytest.fixture(scope="session")
def identity(database: Database) -> Settings:
    database.compose.run(
        "up", "-d", "--wait", "--wait-timeout", "180", "keycloak", timeout=240
    )
    metadata = database.compose.keycloak_discovery()
    issuer = metadata["issuer"]
    assert isinstance(issuer, str)
    seed(database.engines["migration"], issuer)
    return Settings(issuer, "agentops-bff", ORIGIN, token_bytes(32))


def sign_in(client: TestClient, username: str) -> httpx.Response:
    redirect = client.get("/api/v1/auth/login", follow_redirects=False)
    assert redirect.status_code == 303
    with httpx.Client(timeout=10, trust_env=False) as browser:
        page = browser.get(redirect.headers["location"])
        assert page.status_code == 200
        parser = LoginForm()
        parser.feed(page.text)
        assert parser.action
        action = urlsplit(urljoin(str(page.url), parser.action))
        assert action.hostname == page.url.host == "127.0.0.1"
        assert action.netloc == page.url.netloc.decode() and action.scheme == "http"
        # Match browser treatment of Secure cookies on the loopback dev IdP.
        browser.cookies.jar.set_policy(
            DefaultCookiePolicy(secure_protocols=("https", "wss", "http"))
        )
        request = httpx.Request(
            "POST",
            action.geturl(),
            data={
                "username": username,
                "password": f"{username}-demo",
                "credentialId": "",
            },
            headers={"Origin": f"{page.url.scheme}://{page.url.netloc.decode()}"},
        )
        browser.cookies.set_cookie_header(request)
        response = browser.send(request, follow_redirects=False)
        assert response.status_code == 302, response.status_code
    callback = urlsplit(response.headers["location"])
    assert f"{callback.scheme}://{callback.netloc}" == ORIGIN
    session: httpx.Response = client.get(
        f"{callback.path}?{callback.query}", follow_redirects=False
    )
    assert session.status_code == 303, (
        session.json() if session.content else session.status_code
    )
    return session


def test_real_oidc_session_rotation_and_csrf(
    database: Database, identity: Settings
) -> None:
    app = create_app(settings=identity, engine=database.engines["control"])
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.get("/api/v1/me").status_code == 401
        initial = sign_in(client, "local-operator")
        assert "HttpOnly" in initial.headers.get_list("set-cookie")[-1]
        assert "Secure" in initial.headers.get_list("set-cookie")[-1]
        old = client.cookies.get(SESSION_COOKIE)
        assert old
        sign_in(client, "local-operator")
        assert client.cookies.get(SESSION_COOKIE) != old
        with TestClient(app, base_url=ORIGIN, cookies={SESSION_COOKIE: old}) as replay:
            assert replay.get("/api/v1/me").status_code == 401
        me = client.get("/api/v1/me")
        assert me.status_code == 200
        assert {item["team_id"] for item in me.json()["memberships"]} == {
            str(TEAMS["platform"])
        }
        csrf = me.json()["csrf_token"]
        assert (
            client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN}).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/auth/logout",
                headers={
                    "Origin": "https://attacker.invalid",
                    "X-CSRF-Token": csrf,
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/auth/logout",
                headers={
                    "Origin": ORIGIN,
                    "X-CSRF-Token": csrf,
                },
            ).status_code
            == 204
        )
        assert client.get("/api/v1/me").status_code == 401


def test_inactive_membership_and_cross_team_denial(
    database: Database, identity: Settings
) -> None:
    app = create_app(settings=identity, engine=database.engines["control"])
    with TestClient(app, base_url=ORIGIN) as client:
        sign_in(client, "local-operator")
        profile = client.get("/api/v1/me").json()
        actor = UUID(profile["user"]["id"])
        principal = Principal(actor, "Local Operator", "", b"")
        control = database.engines["control"]
        for team, roles in (
            (TEAMS["operations"], {"admin"}),
            (TEAMS["platform"], {"approver"}),
        ):
            with (
                transaction(control, actor_id=actor, team_id=team) as conn,
                pytest.raises(Problem),
            ):
                require_team(conn, principal, team, roles)
        try:
            with database.engines["migration"].begin() as conn:
                conn.execute(
                    text(
                        "UPDATE agentops.memberships SET active=false WHERE user_id=:actor"
                    ),
                    {"actor": actor},
                )
            assert client.get("/api/v1/me").json()["memberships"] == []
            with (
                transaction(control, actor_id=actor, team_id=TEAMS["platform"]) as conn,
                pytest.raises(Problem),
            ):
                require_team(conn, principal, TEAMS["platform"], {"viewer"})
        finally:
            with database.engines["migration"].begin() as conn:
                conn.execute(
                    text(
                        "UPDATE agentops.memberships SET active=true WHERE user_id=:actor"
                    ),
                    {"actor": actor},
                )
