"""Create demo memberships for the fixed local Keycloak realm."""

import os
import re
from uuid import UUID

from sqlalchemy import Engine, text

from database.connection import postgres_engine

TEAMS = {
    "platform": UUID("20000000-0000-4000-8000-000000000001"),
    "operations": UUID("20000000-0000-4000-8000-000000000002"),
}
OPERATOR = UUID("10000000-0000-4000-8000-000000000001")
APPROVER = UUID("10000000-0000-4000-8000-000000000002")


def seed(engine: Engine, issuer: str) -> None:
    if not re.fullmatch(
        r"http://127\.0\.0\.1:[0-9]{1,5}/realms/agentops-local", issuer
    ):
        raise ValueError("Identity seeding requires the local loopback Keycloak realm.")
    with engine.begin() as conn:
        if (
            conn.exec_driver_sql("SELECT current_user").scalar_one()
            != "agentops_migration"
        ):
            raise ValueError("Identity seeding requires the provisioning login.")
        for slug, team in TEAMS.items():
            conn.execute(
                text(
                    "INSERT INTO agentops.teams(id,organization_id,slug,name) "
                    "SELECT :team,id,:slug,:name FROM agentops.organizations ON CONFLICT (id) DO NOTHING"
                ),
                {"team": team, "slug": slug, "name": slug.title()},
            )
        for identity, name in (
            (OPERATOR, "Local Operator"),
            (APPROVER, "Local Approver"),
        ):
            conn.execute(
                text(
                    "INSERT INTO agentops.users(issuer,subject,display_name) VALUES (:issuer,:subject,:name) "
                    "ON CONFLICT (issuer,subject) DO NOTHING"
                ),
                {"issuer": issuer, "subject": str(identity), "name": name},
            )
        for identity, team, roles in (
            (
                OPERATOR,
                TEAMS["platform"],
                ("viewer", "operator", "developer", "admin", "auditor"),
            ),
            (APPROVER, TEAMS["platform"], ("viewer", "approver")),
            (APPROVER, TEAMS["operations"], ("viewer", "approver", "auditor")),
        ):
            for role in roles:
                conn.execute(
                    text(
                        "INSERT INTO agentops.memberships(team_id,user_id,role) "
                        "SELECT :team,id,:role FROM agentops.users WHERE issuer=:issuer AND subject=:subject "
                        "ON CONFLICT (team_id,user_id,role) DO NOTHING"
                    ),
                    {
                        "team": team,
                        "role": role,
                        "issuer": issuer,
                        "subject": str(identity),
                    },
                )


def main() -> None:
    engine = postgres_engine(os.environ["AGENTOPS_MIGRATION_DSN"])
    try:
        seed(engine, os.environ["AGENTOPS_OIDC_ISSUER"])
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
