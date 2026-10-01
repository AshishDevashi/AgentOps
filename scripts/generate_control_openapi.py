"""Reproduce the Control API's public schema without opening a database."""

import json
import sys
from pathlib import Path

from agentops_api.main import create_app
from agentops_api.oidc import Settings

from database.connection import postgres_engine

CONTRACT = Path("contracts/control-api.openapi.json")


def main() -> None:
    engine = postgres_engine(
        "postgresql+psycopg://agentops_control@127.0.0.1:1/agentops"
    )
    try:
        app = create_app(
            settings=Settings(
                "http://127.0.0.1:1/issuer", "schema", "https://127.0.0.1:1", bytes(32)
            ),
            engine=engine,
        )
        output = json.dumps(app.openapi(), sort_keys=True, indent=2) + "\n"
    finally:
        engine.dispose()
    if "--check" in sys.argv:
        if CONTRACT.read_text(encoding="utf-8") != output:
            raise SystemExit(
                "The Control API schema changed. Run make portal-contract."
            )
    else:
        CONTRACT.write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()
