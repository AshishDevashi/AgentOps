"""Local Temporal worker and stable outbox delivery."""

import asyncio
import logging
import os
import re
import signal
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import UUID

from agentops_domain.ecs_identity import trust
from agentops_domain.execution import TERMINAL
from agentops_domain.workload import deployment_key
from agentops_telemetry.runtime import configure, event, operation
from sqlalchemy import Engine, text
from temporalio.api.workflowservice.v1 import RegisterNamespaceRequest
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode, TLSConfig
from temporalio.worker import Worker

from agentops_worker.activities import Activities
from agentops_worker.ecs_launcher import EcsLauncher, Placement
from agentops_worker.workflow import ExecutionRef, ExecutionWorkflow, workflow_id
from database.connection import postgres_engine, transaction
from database.events import Lease, claim, finish

LOG = logging.getLogger("agentops.worker")


class Dispatch:
    def __init__(self, engine: Engine, client: Client, task_queue: str) -> None:
        self.engine, self.client, self.task_queue = engine, client, task_queue

    async def send(self, lease: Lease) -> None:
        kind = lease.kind
        approval_id = None
        if kind == "approval.updated" and set(lease.payload) == {"approval_id"}:
            raw = lease.payload["approval_id"]
            if not isinstance(raw, str):
                raise ValueError("Unexpected approval event.")
            approval_id = str(UUID(raw))
        elif lease.payload != {"execution_id": str(lease.aggregate_id)}:
            raise ValueError("Unexpected outbox payload.")
        with transaction(self.engine, team_id=lease.team_id) as conn:
            row = conn.execute(
                text(
                    "SELECT state,trace_parent FROM agentops.executions WHERE id=:id AND team_id=:team"
                ),
                {"id": lease.aggregate_id, "team": lease.team_id},
            ).one()
        if row.state in TERMINAL:
            return
        with operation(
            "temporal.outbox_delivery",
            execution=lease.aggregate_id,
            link_to=row.trace_parent,
        ):
            await self.deliver(lease, approval_id)

    async def deliver(self, lease: Lease, approval_id: str | None) -> None:
        ref = ExecutionRef(str(lease.team_id), str(lease.aggregate_id))
        name = workflow_id(ref.execution_id)
        if lease.kind == "execution.start":
            try:
                await self.client.start_workflow(
                    ExecutionWorkflow.run,
                    ref,
                    id=name,
                    task_queue=self.task_queue,
                    id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                    execution_timeout=timedelta(hours=25),
                    rpc_timeout=timedelta(seconds=5),
                )
            except WorkflowAlreadyStartedError:
                return
        elif lease.kind == "execution.cancel":
            await self.client.get_workflow_handle(name).signal(
                ExecutionWorkflow.cancel_requested,
                ref.execution_id,
                rpc_timeout=timedelta(seconds=5),
            )
        elif lease.kind == "approval.updated" and approval_id is not None:
            await self.client.get_workflow_handle(name).signal(
                ExecutionWorkflow.approval_updated,
                approval_id,
                rpc_timeout=timedelta(seconds=5),
            )
        else:
            raise ValueError("Unknown outbox kind.")

    async def tick(self) -> None:
        for item in await asyncio.to_thread(claim, self.engine, limit=3, seconds=30):
            success = False
            try:
                await self.send(item)
                success = True
            except (RPCError, ValueError, TimeoutError):
                LOG.warning("outbox_delivery_failed event_id=%s", item.id)
                event("outbox.delivery_failed", execution=item.aggregate_id)
            with transaction(self.engine, team_id=item.team_id) as conn:
                finish(conn, item, success=success)

    async def run(self) -> None:
        while True:
            await self.tick()
            await asyncio.sleep(1)


def build_worker(
    client: Client,
    queue: str,
    activities: Activities,
    executor: ThreadPoolExecutor,
) -> Worker:
    return Worker(
        client,
        task_queue=queue,
        workflows=[ExecutionWorkflow],
        activities=[
            activities.prepare,
            activities.run_turn,
            activities.deny,
            activities.authorize_tool,
            activities.poll_approval,
            activities.dispatch_tool,
            activities.finish,
        ],
        activity_executor=executor,
        max_concurrent_activities=5,
    )


async def connect_local(address: str, namespace: str) -> Client:
    if not re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", address) or not re.fullmatch(
        r"[a-z0-9-]{1,64}", namespace
    ):
        raise ValueError(
            "Local worker requires a loopback Temporal address and namespace slug."
        )
    return await Client.connect(address, namespace=namespace)


async def main() -> None:
    configure("agentops-worker")
    namespace = os.environ.get("AGENTOPS_TEMPORAL_NAMESPACE", "agentops-local")
    queue = os.environ.get("AGENTOPS_TEMPORAL_TASK_QUEUE", "agentops-local")
    engine = postgres_engine(os.environ["AGENTOPS_WORKER_DSN"])
    origin = os.environ["AGENTOPS_GATEWAY_ORIGIN"]
    local = os.environ.get("AGENTOPS_ENVIRONMENT", "local") == "local"
    try:
        address = os.environ["AGENTOPS_TEMPORAL_ADDRESS"]
        key = deployment_key(os.environ["AGENTOPS_WORKER_PROOF_KEY"])
        if local:
            client = await connect_local(address, namespace)
            request = RegisterNamespaceRequest(namespace=namespace)
            request.workflow_execution_retention_period.FromTimedelta(timedelta(days=3))
            try:
                await client.workflow_service.register_namespace(
                    request, timeout=timedelta(seconds=10)
                )
            except RPCError as error:
                if error.status != RPCStatusCode.ALREADY_EXISTS:
                    raise
            activities = Activities(engine, origin, worker_key=key)
        else:
            if os.environ.get("AGENTOPS_ENABLE_ECS_BOOTSTRAP") != "1":
                raise ValueError("Cloud runner bootstrap requires explicit activation.")
            ca = os.environ["AGENTOPS_WORKLOAD_CA_PEM"]
            client = await Client.connect(
                address,
                namespace=namespace,
                tls=TLSConfig(
                    server_root_ca_cert=ca.encode(),
                    client_cert=os.environ[
                        "AGENTOPS_TEMPORAL_CLIENT_CERT_PEM"
                    ].encode(),
                    client_private_key=os.environ[
                        "AGENTOPS_TEMPORAL_CLIENT_KEY_PEM"
                    ].encode(),
                ),
            )
            activities = Activities(
                engine,
                origin,
                EcsLauncher(engine, Placement.from_environment()),
                worker_key=key,
                workload_ca=trust(ca),
            )
        dispatch = Dispatch(engine, client, queue)
        stop = asyncio.Event()
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
        with ThreadPoolExecutor(max_workers=5) as executor:
            async with build_worker(client, queue, activities, executor):
                work = asyncio.create_task(dispatch.run())
                shutdown = asyncio.create_task(stop.wait())
                try:
                    done, _ = await asyncio.wait(
                        {work, shutdown}, return_when=asyncio.FIRST_COMPLETED
                    )
                    if work in done:
                        await work
                finally:
                    work.cancel()
                    shutdown.cancel()
                    await asyncio.gather(work, shutdown, return_exceptions=True)
    finally:
        engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
