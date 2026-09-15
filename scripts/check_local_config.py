"""Verify the AO-001 fake-mode dotenv files without sourcing them."""

from pathlib import Path

FAKE_SETTINGS = {
    "AGENTOPS_ENVIRONMENT": "local",
    "AGENTOPS_MODEL_PROVIDER": "fake",
    "AGENTOPS_TOOL_PROVIDER": "fake",
    "AWS_EC2_METADATA_DISABLED": "true",
}


def validate_local_config(path: Path) -> None:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name}: expected a regular file")

    found: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue

        key, separator, value = line.partition("=")
        if not separator or key not in FAKE_SETTINGS:
            raise ValueError(f"{path.name}:{number}: unexpected setting")
        if key in found:
            raise ValueError(f"{path.name}:{number}: duplicate setting")
        if value != FAKE_SETTINGS[key]:
            raise ValueError(f"{path.name}:{number}: expected local fake-mode value")
        found.add(key)

    if found != FAKE_SETTINGS.keys():
        raise ValueError(f"{path.name}: missing required local fake-mode settings")


def main() -> None:
    local_config = Path(".env")
    try:
        validate_local_config(Path(".env.example"))
        if local_config.exists() or local_config.is_symlink():
            validate_local_config(local_config)
    except (OSError, UnicodeError):
        raise SystemExit("Local configuration must be readable UTF-8.") from None
    except ValueError as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
