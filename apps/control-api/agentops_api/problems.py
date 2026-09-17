"""Sanitized API problem responses."""

from fastapi import Request
from fastapi.responses import JSONResponse


class Problem(Exception):
    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.detail = detail


def problem_response(request: Request, problem: Problem) -> JSONResponse:
    return JSONResponse(
        {
            "type": f"urn:agentops:problem:{problem.code}",
            "title": problem.code.replace("_", " "),
            "status": problem.status,
            "detail": problem.detail,
            "code": problem.code,
            "request_id": request.state.request_id,
        },
        status_code=problem.status,
        media_type="application/problem+json",
    )
