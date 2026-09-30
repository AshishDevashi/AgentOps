"""Bounded request bodies and strict JSON before endpoint decoding."""

from uuid import uuid4

from agentops_domain.wire import strict_json
from fastapi import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from agentops_api.problems import Problem, problem_response


class BoundedRequests:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        request.state.request_id = (
            getattr(request.state, "request_id", None) or uuid4().hex
        )
        body = bytearray()
        failure = None
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > 262144:
                failure = Problem(413, "request_too_large", "Request exceeds 256 KiB.")
                break
            if not message.get("more_body", False):
                break
        if (
            failure is None
            and body
            and request.headers.get("content-type", "").split(";")[0]
            == "application/json"
        ):
            try:
                strict_json(body)
            except (ValueError, RecursionError):
                failure = Problem(422, "invalid_json", "Request JSON is invalid.")
        if failure is not None:
            response = problem_response(request, failure)
            response.headers.update(
                {"Cache-Control": "no-store", "X-Request-ID": request.state.request_id}
            )
            await response(scope, receive, send)
            return
        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)
