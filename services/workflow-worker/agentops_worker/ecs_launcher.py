"""Launch only the reviewed runner revision on the configured private placement."""

import os
import re
from dataclasses import dataclass
from importlib import import_module
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

from agentops_domain.ecs_identity import private_origin
from sqlalchemy import Engine, text

from database.connection import transaction
from database.runtime import Capability


@dataclass(frozen=True)
class Placement:
    region: str
    cluster: str
    task: str
    subnets: tuple[str, ...]
    group: str

    @classmethod
    def from_environment(cls) -> "Placement":
        region = os.environ["AWS_REGION"]
        cluster = os.environ["AGENTOPS_ECS_CLUSTER"]
        task = os.environ["AGENTOPS_RUNNER_TASK"]
        subnets = tuple(os.environ["AGENTOPS_RUNNER_SUBNETS"].split(","))
        group = os.environ["AGENTOPS_RUNNER_SECURITY_GROUP"]
        match = re.fullmatch(
            rf"arn:aws:ecs:{re.escape(region)}:([0-9]{{12}}):cluster/([a-z0-9-]+)",
            cluster,
        )
        if (
            not match
            or not re.fullmatch(
                rf"arn:aws:ecs:{re.escape(region)}:{match[1]}:task-definition/{match[2]}-runner:[1-9][0-9]*",
                task,
            )
            or len(set(subnets)) != 2
            or not all(re.fullmatch(r"subnet-[a-f0-9]{8,17}", item) for item in subnets)
            or not re.fullmatch(r"sg-[a-f0-9]{8,17}", group)
        ):
            raise ValueError("Reviewed runner placement and exact revision required.")
        return cls(region, cluster, task, subnets, group)


@dataclass(frozen=True)
class EcsLauncher:
    engine: Engine
    placement: Placement

    def __call__(self, origin: str, capability: Capability, seconds: float) -> None:
        if (
            not private_origin(origin)
            or capability.team is None
            or not 0 < seconds <= 120
        ):
            raise ValueError("Invalid ECS runner launch request.")
        session = import_module("boto3").Session(region_name=self.placement.region)
        identity = session.get_credentials()
        if identity is None or identity.method != "container-role":
            raise ValueError("ECS launcher requires its own task role.")
        client = session.client(
            "ecs",
            config=import_module("botocore.config").Config(
                read_timeout=3, connect_timeout=2, retries={"total_max_attempts": 1}
            ),
        )
        errors = import_module("botocore.exceptions")
        try:
            self.launch(client, capability, seconds)
        except (errors.BotoCoreError, errors.ClientError, KeyError, TypeError):
            raise RuntimeError("ECS runner did not complete.") from None
        finally:
            client.close()

    def launch(self, client: Any, capability: Capability, seconds: float) -> None:
        challenge = uuid4()
        deadline = monotonic() + seconds
        request = client.run_task(
            cluster=self.placement.cluster,
            taskDefinition=self.placement.task,
            count=1,
            clientToken=str(capability.id),
            launchType="FARGATE",
            platformVersion="1.4.0",
            enableExecuteCommand=False,
            startedBy=str(capability.id),
            networkConfiguration={
                "awsvpcConfiguration": {
                    "subnets": list(self.placement.subnets),
                    "securityGroups": [self.placement.group],
                    "assignPublicIp": "DISABLED",
                }
            },
            overrides={
                "containerOverrides": [
                    {
                        "name": "runner",
                        "environment": [
                            {
                                "name": "AGENTOPS_RUNNER_SESSION",
                                "value": str(capability.id),
                            },
                            {
                                "name": "AGENTOPS_RUNNER_CHALLENGE",
                                "value": str(challenge),
                            },
                        ],
                    }
                ]
            },
            tags=[{"key": "AgentOpsManaged", "value": "runner"}],
        )
        tasks = request.get("tasks", [])
        if request.get("failures") or len(tasks) != 1:
            raise RuntimeError("No unique ECS runner task was launched.")
        arn = tasks[0]["taskArn"]
        prefix = self.placement.cluster.replace(":cluster/", ":task/") + "/"
        if not re.fullmatch(re.escape(prefix) + r"[0-9a-f]{32}", arn):
            raise RuntimeError("Unexpected ECS task identity.")
        stopped = False
        try:
            with transaction(self.engine, team_id=capability.team) as conn:
                bound = conn.execute(
                    text("""
                        UPDATE agentops.runtime_sessions
                        SET bootstrap_task=:task,bootstrap_challenge=:challenge
                        WHERE id=:id AND bootstrap_task IS NULL AND revoked_at IS NULL
                          AND expires_at>clock_timestamp() RETURNING id
                    """),
                    {"id": capability.id, "task": arn, "challenge": challenge},
                ).scalar_one_or_none()
            if bound is None:
                raise RuntimeError("Runner launch expired before it could be bound.")
            while monotonic() < deadline:
                reply = client.describe_tasks(
                    cluster=self.placement.cluster, tasks=[arn]
                )
                items = reply.get("tasks", [])
                if len(items) == 1 and items[0].get("lastStatus") == "STOPPED":
                    stopped = True
                    containers = items[0].get("containers", [])
                    if len(containers) == 1 and containers[0].get("exitCode") == 0:
                        return
                    raise RuntimeError("ECS runner exited unsuccessfully.")
                with transaction(self.engine, team_id=capability.team) as conn:
                    active = conn.execute(
                        text("""
                          SELECT e.state='RUNNING' AND s.expires_at>clock_timestamp()
                          FROM agentops.runtime_sessions s JOIN agentops.executions e
                           ON (e.id,e.team_id)=(s.execution_id,s.team_id) WHERE s.id=:id
                        """),
                        {"id": capability.id},
                    ).scalar_one_or_none()
                if not active:
                    raise RuntimeError("Execution no longer accepts a runner.")
                sleep(min(1.0, max(0.0, deadline - monotonic())))
            raise TimeoutError("ECS runner deadline exceeded.")
        finally:
            if not stopped:
                client.stop_task(
                    cluster=self.placement.cluster,
                    task=arn,
                    reason="AgentOps turn ended",
                )
