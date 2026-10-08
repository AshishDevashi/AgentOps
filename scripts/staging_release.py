"""Release or restore reviewed ECS revisions from protected deployment inputs."""

import argparse
import json
import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

SERVICES = ("control-api", "web-portal", "workflow-worker", "tool-gateway")


@dataclass(frozen=True)
class Release:
    account: str
    region: str
    cluster: str
    subnets: tuple[str, ...]
    migration_security_group: str
    migration: str
    revisions: dict[str, str]
    health_origin: str

    @classmethod
    def load(cls, env: Mapping[str, str]) -> "Release":
        account, region = env["AGENTOPS_AWS_ACCOUNT"], env["AWS_REGION"]
        if not re.fullmatch("[0-9]{12}", account) or not re.fullmatch(
            "[a-z]{2}-[a-z]+-[0-9]+", region
        ):
            raise ValueError("Use the reviewed sandbox account and region.")
        prefix = f"arn:aws:ecs:{region}:{account}"
        revisions = json.loads(env["AGENTOPS_SERVICE_REVISIONS"])
        migration = env["AGENTOPS_MIGRATION_TASK"]
        group = env["AGENTOPS_MIGRATION_SECURITY_GROUP"]
        subnets = tuple(env["AGENTOPS_PRIVATE_SUBNETS"].split(","))
        health_origin = env["AGENTOPS_HEALTH_ORIGIN"]
        health = urlsplit(health_origin)
        if (
            not isinstance(revisions, dict)
            or set(revisions) != set(SERVICES)
            or any(
                not isinstance(value, str)
                or not re.fullmatch(
                    re.escape(prefix)
                    + f":task-definition/agentops-staging-{service}:[1-9][0-9]*",
                    value,
                )
                for service, value in revisions.items()
            )
            or not re.fullmatch(
                re.escape(prefix)
                + r":task-definition/agentops-staging-migration:[1-9][0-9]*",
                migration,
            )
            or len(set(subnets)) != 2
            or any(not re.fullmatch(r"subnet-[a-f0-9]{8,17}", item) for item in subnets)
            or not re.fullmatch(r"sg-[a-f0-9]{8,17}", group)
            or health.scheme != "https"
            or not health.hostname
            or any(
                [
                    health.path,
                    health.query,
                    health.fragment,
                    health.username,
                    health.password,
                ]
            )
        ):
            raise ValueError(
                "Use exact reviewed ECS revisions, private placement and a trusted HTTPS origin."
            )
        return cls(
            account,
            region,
            f"{prefix}:cluster/agentops-staging",
            subnets,
            group,
            migration,
            revisions,
            health_origin,
        )


def aws(*args: str) -> Any:
    reply = subprocess.run(
        ["aws", "--no-cli-pager", "--output", "json", *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=240,
    ).stdout
    return json.loads(reply) if reply else None


def deploy(release: Release, rollback: bool) -> None:
    if aws("sts", "get-caller-identity")["Account"] != release.account:
        raise ValueError("AWS identity is outside the reviewed sandbox.")
    if not rollback:
        network = json.dumps(
            {
                "awsvpcConfiguration": {
                    "subnets": release.subnets,
                    "securityGroups": [release.migration_security_group],
                    "assignPublicIp": "DISABLED",
                }
            }
        )
        result = aws(
            "ecs",
            "run-task",
            "--cluster",
            release.cluster,
            "--task-definition",
            release.migration,
            "--launch-type",
            "FARGATE",
            "--network-configuration",
            network,
        )
        if result.get("failures") or len(result.get("tasks", [])) != 1:
            raise ValueError("Migration task could not be started.")
        task = result["tasks"][0]["taskArn"]
        aws(
            "ecs",
            "wait",
            "tasks-stopped",
            "--cluster",
            release.cluster,
            "--tasks",
            task,
        )
        examined = aws(
            "ecs", "describe-tasks", "--cluster", release.cluster, "--tasks", task
        )
        if len(examined.get("tasks", [])) != 1 or [
            item.get("exitCode") for item in examined["tasks"][0].get("containers", [])
        ] != [0]:
            raise ValueError("Migration did not succeed.")
    for service in SERVICES:
        aws(
            "ecs",
            "update-service",
            "--cluster",
            release.cluster,
            "--service",
            service,
            "--task-definition",
            release.revisions[service],
        )
    aws(
        "ecs",
        "wait",
        "services-stable",
        "--cluster",
        release.cluster,
        "--services",
        *SERVICES,
    )
    services = aws(
        "ecs",
        "describe-services",
        "--cluster",
        release.cluster,
        "--services",
        *SERVICES,
    )
    active = {
        item["serviceName"]: item["taskDefinition"]
        for item in services.get("services", [])
    }
    if active != release.revisions or any(
        item["runningCount"] < 1 or item["runningCount"] != item["desiredCount"]
        for item in services["services"]
    ):
        raise ValueError(
            "The stable service revisions do not match the approved release."
        )
    subprocess.run(
        [
            "curl",
            "--proto",
            "=https",
            "--fail",
            "--silent",
            "--show-error",
            "--max-time",
            "15",
            release.health_origin + "/livez",
        ],
        check=True,
        timeout=20,
        stdout=subprocess.DEVNULL,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("check", "deploy", "rollback"))
    mode = parser.parse_args().mode
    try:
        release = Release.load(os.environ)
        if mode != "check":
            deploy(release, rollback=mode == "rollback")
    except (KeyError, ValueError, subprocess.SubprocessError):
        raise SystemExit(
            "Staging release command failed. Check the protected inputs and service status."
        ) from None


if __name__ == "__main__":
    main()
