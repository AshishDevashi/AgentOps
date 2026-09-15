from pathlib import Path
from subprocess import run

import pytest

from scripts.check_local_config import validate_local_config

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / ".env.example"


def test_committed_example_is_fake_only() -> None:
    validate_local_config(EXAMPLE)


@pytest.mark.parametrize(
    ("original", "replacement", "error"),
    [
        ("AGENTOPS_ENVIRONMENT=local", "AGENTOPS_ENVIRONMENT=staging", "fake-mode"),
        (
            "AGENTOPS_MODEL_PROVIDER=fake",
            "AGENTOPS_MODEL_PROVIDER=bedrock",
            "fake-mode",
        ),
        ("AGENTOPS_TOOL_PROVIDER=fake", "AGENTOPS_TOOL_PROVIDER=aws", "fake-mode"),
        (
            "AWS_EC2_METADATA_DISABLED=true",
            "AWS_EC2_METADATA_DISABLED=false",
            "fake-mode",
        ),
        ("AGENTOPS_MODEL_PROVIDER=fake", "", "missing"),
        ("", "AGENTOPS_MODEL_PROVIDER=fake", "duplicate"),
        ("", "AWS_ACCESS_KEY_ID=synthetic-fixture", "unexpected"),
        ("", "$(touch marker)", "unexpected"),
    ],
)
def test_rejects_unsafe_dotenv(
    tmp_path: Path, original: str, replacement: str, error: str
) -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        text.replace(original, replacement) if original else text + replacement + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=error) as caught:
        validate_local_config(dotenv)
    assert not replacement or replacement not in str(caught.value)


def test_rejects_dotenv_symlink(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.symlink_to(EXAMPLE)
    with pytest.raises(ValueError, match="regular file"):
        validate_local_config(dotenv)


@pytest.mark.parametrize(
    ("confirmation", "message"),
    [
        ("", "requires CONFIRM_LOCAL_RESET=1"),
        ("0", "requires CONFIRM_LOCAL_RESET=1"),
        ("1", "requires local synthetic demo data from AO-020"),
    ],
)
def test_reset_is_guarded_and_unavailable(confirmation: str, message: str) -> None:
    result = run(
        ["make", "reset-demo", f"CONFIRM_LOCAL_RESET={confirmation}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert message in result.stderr
