"""Offline binding check for the future AWS-authenticated bootstrap broker."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

TASK = re.compile(
    r"^arn:aws:ecs:[a-z0-9-]+:([0-9]{12}):task/[A-Za-z0-9_-]+/([0-9a-f]{32})$"
)
ROLE = re.compile(
    r"^arn:aws:iam::([0-9]{12}):role/(?:[A-Za-z0-9_+=,.@/-]+/)?([A-Za-z0-9_+=,.@-]+)$"
)


@dataclass(frozen=True)
class ExpectedTask:
    task_arn: str
    role_arn: str
    role_unique_id: str
    turn_id: UUID
    challenge: UUID


@dataclass(frozen=True)
class VerifiedIdentity:
    """Only a trusted SigV4/STS verifier may construct this input in staging."""

    arn: str
    principal_id: str
    signed_turn: UUID
    signed_challenge: UUID
    audience: str
    signed_at: datetime


def matches(expected: ExpectedTask, verified: VerifiedIdentity, now: datetime) -> bool:
    task, role = TASK.fullmatch(expected.task_arn), ROLE.fullmatch(expected.role_arn)
    if not task or not role or task[1] != role[1]:
        return False
    if now.utcoffset() is None or verified.signed_at.utcoffset() is None:
        return False
    return (
        verified.arn == f"arn:aws:sts::{role[1]}:assumed-role/{role[2]}/{task[2]}"
        and verified.principal_id == f"{expected.role_unique_id}:{task[2]}"
        and verified.signed_turn == expected.turn_id
        and verified.signed_challenge == expected.challenge
        and verified.audience == "agentops.runner.bootstrap.v1"
        and timedelta(0) <= now - verified.signed_at <= timedelta(seconds=30)
    )
