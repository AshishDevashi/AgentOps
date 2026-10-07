"""Serve the release portal behind the BFF's shared ALB origin."""

from pathlib import Path

from agentops_api.portal import mount_portal
from agentops_api.problems import Problem
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


def create_app() -> FastAPI:
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    @app.exception_handler(Problem)
    async def unavailable(_: Request, error: Problem) -> JSONResponse:
        return JSONResponse({"detail": error.detail}, status_code=error.status)

    @app.get("/livez")
    def live() -> dict[str, str]:
        return {"status": "live"}

    mount_portal(app, Path("/srv/agentops/portal"))
    return app
