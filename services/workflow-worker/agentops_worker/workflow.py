"""Deterministic Temporal workflow. History carries references and status only."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError


@dataclass(frozen=True)
class ExecutionRef:
    team_id: str
    execution_id: str


@dataclass(frozen=True)
class Bounds:
    state: str
    turns: int
    tools: int
    remaining: float
    turn_seconds: int = 25


@dataclass(frozen=True)
class Turn:
    ref: ExecutionRef
    ordinal: int
    seconds: float


@dataclass(frozen=True)
class Finish:
    ref: ExecutionRef
    state: str
    reason: str


@dataclass(frozen=True)
class ApprovalWait:
    state: str
    approval_id: str
    expires_at: str
    remaining: float


DB_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    maximum_interval=timedelta(seconds=10),
    maximum_attempts=3,
)
TURN_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    maximum_interval=timedelta(seconds=4),
    maximum_attempts=2,
)


def workflow_id(execution_id: str) -> str:
    return f"execution:{execution_id}"


@workflow.defn
class ExecutionWorkflow:
    def __init__(self) -> None:
        self.stop = False
        self.approval_wake = 0

    @workflow.signal
    def cancel_requested(self, execution_id: str) -> None:
        if workflow.info().workflow_id == workflow_id(execution_id):
            self.stop = True

    @workflow.signal
    def approval_updated(self, approval_id: str) -> None:
        if len(approval_id) == 36:
            self.approval_wake += 1

    async def wait_for_approval(self, ref: ExecutionRef, ordinal: int) -> ApprovalWait:
        while not self.stop:
            wake = self.approval_wake
            result: ApprovalWait = await workflow.execute_activity(
                "poll_tool_approval",
                Turn(ref, ordinal, 0),
                result_type=ApprovalWait,
                start_to_close_timeout=timedelta(seconds=10),
                retry_policy=DB_RETRY,
            )
            if result.state != "PENDING":
                return result
            expires = datetime.fromisoformat(result.expires_at)
            interval = min(15, max(0.5, (expires - workflow.now()).total_seconds()))
            try:
                await workflow.wait_condition(
                    lambda: self.stop or self.approval_wake != wake,
                    timeout=timedelta(seconds=interval),
                )
            except TimeoutError:
                continue
        return ApprovalWait("CANCELLED", "", "", 0)

    async def dispatch(self, ref: ExecutionRef, ordinal: int) -> str:
        deadline = workflow.now() + timedelta(seconds=65)
        while workflow.now() < deadline:
            result: str = await workflow.execute_activity(
                "dispatch_tool",
                Turn(ref, ordinal, 0),
                result_type=str,
                start_to_close_timeout=timedelta(seconds=10),
                retry_policy=DB_RETRY,
            )
            if result != "DISPATCHING":
                return result
            await workflow.sleep(1)
        return "UNKNOWN"

    @workflow.run
    async def run(self, ref: ExecutionRef) -> str:
        bounds: Bounds = await workflow.execute_activity(
            "prepare_execution",
            ref,
            result_type=Bounds,
            start_to_close_timeout=timedelta(seconds=10),
            retry_policy=DB_RETRY,
        )
        if bounds.state != "RUNNING":
            return bounds.state

        deadline = workflow.now() + timedelta(seconds=bounds.remaining)
        tools = 0
        state, reason = "FAILED", "model_turn_limit"
        for ordinal in range(1, bounds.turns + 1):
            remaining = (deadline - workflow.now()).total_seconds()
            if self.stop:
                state, reason = "CANCELLED", "cancel_signal"
                break
            if remaining <= 0:
                state, reason = "TIMED_OUT", "execution_deadline"
                break
            try:
                outcome = await workflow.execute_activity(
                    "execute_turn",
                    Turn(ref, ordinal, min(remaining, bounds.turn_seconds)),
                    result_type=str,
                    start_to_close_timeout=timedelta(
                        seconds=min(remaining, bounds.turn_seconds + 5)
                    ),
                    schedule_to_close_timeout=timedelta(seconds=remaining),
                    heartbeat_timeout=timedelta(seconds=min(remaining, 3)),
                    retry_policy=TURN_RETRY,
                )
            except ActivityError:
                state, reason = (
                    ("TIMED_OUT", "execution_deadline")
                    if workflow.now() >= deadline
                    else ("FAILED", "runner_failed")
                )
                break
            if self.stop:
                state, reason = "CANCELLED", "cancel_signal"
                break
            if outcome == "final":
                state, reason = "SUCCEEDED", "final_result"
                break
            if outcome != "tool_call":
                state, reason = "FAILED", "runtime_unavailable"
                break
            if workflow.patched("invocation-authorization-v1"):
                try:
                    authorization = await workflow.execute_activity(
                        "authorize_tool_proposal",
                        Turn(ref, ordinal, 0),
                        result_type=str,
                        start_to_close_timeout=timedelta(seconds=10),
                        retry_policy=DB_RETRY,
                    )
                    if authorization == "WAITING_APPROVAL" and workflow.patched(
                        "durable-approvals-v1"
                    ):
                        approval = await self.wait_for_approval(ref, ordinal)
                        if self.stop:
                            state, reason = "CANCELLED", "cancel_signal"
                            break
                        deadline = workflow.now() + timedelta(
                            seconds=approval.remaining
                        )
                        authorization = (
                            "AUTHORIZED" if approval.state == "APPROVED" else "DENIED"
                        )
                except ActivityError:
                    state, reason = "FAILED", "gateway_authorization_unavailable"
                    break
                if authorization != "DENIED":
                    if not workflow.patched("safe-tool-dispatch-v1"):
                        state, reason = "FAILED", "gateway_dispatch_unavailable"
                        break
                    try:
                        dispatch = await self.dispatch(ref, ordinal)
                    except ActivityError:
                        state, reason = "FAILED", "dispatch_unavailable"
                        break
                    if dispatch == "UNKNOWN":
                        state, reason = "FAILED", "dispatch_outcome_unknown"
                        break
                    if dispatch == "SUCCEEDED":
                        tools += 1
                        continue
                    if dispatch != "DENIED":
                        state, reason = "FAILED", "dispatch_failed"
                        break
            else:
                await workflow.execute_activity(
                    "deny_tool_proposal",
                    Turn(ref, ordinal, 0),
                    start_to_close_timeout=timedelta(seconds=10),
                    retry_policy=DB_RETRY,
                )
            tools += 1
            if tools >= bounds.tools:
                state, reason = "FAILED", "tool_budget_exhausted"
                break
        finished: str = await workflow.execute_activity(
            "finish_execution",
            Finish(ref, state, reason),
            result_type=str,
            start_to_close_timeout=timedelta(seconds=10),
            retry_policy=DB_RETRY,
        )
        return finished
