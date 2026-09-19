"""Generate the manifest schema committed with the API contract."""

import json
from pathlib import Path

from agentops_domain.manifest import Manifest

SCHEMA = Path("contracts/agent-manifest-v1.schema.json")


def render() -> str:
    return (
        json.dumps(
            {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                **Manifest.model_json_schema(by_alias=True),
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )


if __name__ == "__main__":
    SCHEMA.write_text(render(), encoding="utf-8")
