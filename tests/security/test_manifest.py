import json
from pathlib import Path

import pytest
from agentops_domain.manifest import parse_manifest

from scripts.generate_manifest_schema import SCHEMA, render

EXAMPLE = (
    Path("contracts/AGENT_MANIFEST.md")
    .read_text(encoding="utf-8")
    .split("```yaml\n", 1)[1]
    .split("```", 1)[0]
)


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ("kind: Agent", "kind: Agent\nkind: Agent"),
        (
            "identityProfile: sandbox-readonly",
            "identityProfile: sandbox-readonly\n  roleArn: arn:aws:iam::123456789012:role/root",
        ),
        ("model: demo-v1", "model: demo-v1\n    endpoint: https://example.invalid"),
        (
            "instructions: Inspect allowed resources and report evidence.",
            "instructions: https://example.invalid",
        ),
        (
            "instructions: Inspect allowed resources and report evidence.",
            "instructions: Inspect resources\n  code: print(1)",
        ),
        ("model: demo-v1", "model: unknown-v1"),
        ("name: cloud-investigator", "name: !!str cloud-investigator"),
        ("description: Investigate sandbox infrastructure", "description: *alias"),
        ("maxToolCalls: 20", "maxToolCalls: true"),
    ],
)
def test_manifest_rejects_unsupported_inputs(original: str, replacement: str) -> None:
    with pytest.raises(ValueError):
        parse_manifest(EXAMPLE.replace(original, replacement).encode())


def test_manifest_canonicalizes_yaml_and_json() -> None:
    item = parse_manifest(EXAMPLE.encode())
    portal = parse_manifest(
        json.dumps(item.model_dump(mode="json", by_alias=True)).encode()
    )
    assert item.digest() == portal.digest()
    assert SCHEMA.read_text(encoding="utf-8") == render()
