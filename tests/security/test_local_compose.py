import os
import sys
from subprocess import run
from unittest.mock import patch

import pytest

from scripts import local_compose


def test_confirmed_reset_refuses_remote_docker() -> None:
    result = run(
        ["make", "reset-demo", "CONFIRM_LOCAL_RESET=1"],
        cwd=local_compose.ROOT,
        env={
            **os.environ,
            "DOCKER_CONTEXT": "",
            "DOCKER_HOST": "tcp://remote.invalid:2375",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "requires a local Unix Docker endpoint" in result.stderr


def test_confirmed_reset_is_scoped_to_checkout(monkeypatch: pytest.MonkeyPatch) -> None:
    endpoint = "unix:///tmp/agentops-test.sock"
    monkeypatch.setenv("CONFIRM_LOCAL_RESET", "1")
    monkeypatch.setenv("DOCKER_HOST", endpoint)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "unrelated-stack")
    monkeypatch.setattr(sys, "argv", ["local_compose.py", "reset-demo"])
    with patch("scripts.local_compose.run") as docker:
        local_compose.main()

    docker.assert_called_once()
    args = docker.call_args.args[0]
    assert args[:6] == [
        "docker",
        "--host",
        endpoint,
        "compose",
        "--project-name",
        local_compose.LOCAL_PROJECT,
    ]
    assert args[-2:] == ["down", "--volumes"]
