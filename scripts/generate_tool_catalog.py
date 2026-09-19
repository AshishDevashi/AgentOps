"""Render the reviewed v1 tool contract and its migration snapshot."""

import json
from pathlib import Path

from agentops_domain.tools import CATALOG

CONTRACT = Path("contracts/tool-catalog-v1.json")
SNAPSHOT = Path("database/migrations/versions/0004_tool_catalog.sql")


def contract() -> str:
    return (
        json.dumps(
            [tool.definition() for tool in CATALOG.values()], indent=2, sort_keys=True
        )
        + "\n"
    )


def snapshot() -> str:
    lines = ["-- Immutable snapshot of reviewed AO-006 tool version 1 definitions."]
    for tool in CATALOG.values():
        lines.extend(
            (
                f"INSERT INTO agentops.tools (slug) VALUES ('{tool.name}') ON CONFLICT (slug) DO NOTHING;",
                "INSERT INTO agentops.tool_versions (tool_id,version,input_schema,output_schema,adapter_key,risk,digest)",
                f"SELECT id, {tool.version}, $json${json.dumps(tool.input_schema, sort_keys=True)}$json$,",
                f"$json${json.dumps(tool.output_schema, sort_keys=True)}$json$, '{tool.name}', '{tool.risk}',",
                f"decode('{tool.digest.hex()}','hex') FROM agentops.tools WHERE slug='{tool.name}'",
                "ON CONFLICT (tool_id,version) DO NOTHING;",
            )
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    CONTRACT.write_text(contract(), encoding="utf-8")
    SNAPSHOT.write_text(snapshot(), encoding="utf-8")
