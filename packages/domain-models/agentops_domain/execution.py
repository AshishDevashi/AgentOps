"""Execution budget and persistence-boundary text normalization."""

import re
from typing import Literal

ExecutionState = Literal[
    "QUEUED",
    "RUNNING",
    "WAITING_APPROVAL",
    "CANCELLING",
    "CANCELLED",
    "SUCCEEDED",
    "FAILED",
    "TIMED_OUT",
    "NEEDS_RECONCILIATION",
]
TERMINAL = frozenset({"SUCCEEDED", "FAILED", "CANCELLED", "TIMED_OUT"})
_SECRET = re.compile(
    r"(?is)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
    r"|\b(?:password|secret|api[_ -]?key|access[_ -]?token)\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
    r"|\bBearer\s+[A-Za-z0-9._~+/=-]+"
    r"|\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
)


def redact(value: str) -> str:
    return _SECRET.sub("[REDACTED]", value)
