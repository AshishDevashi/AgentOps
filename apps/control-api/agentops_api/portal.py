"""Serve the built portal on the trusted BFF origin."""

from pathlib import Path

from fastapi import FastAPI
from starlette.responses import FileResponse
from starlette.staticfiles import StaticFiles

from agentops_api.problems import Problem

ROUTES = {
    "agents",
    "tools",
    "executions",
    "approvals",
    "audit",
    "policies",
    "observability",
    "settings",
}


def mount_portal(app: FastAPI, root: Path) -> None:
    index = root / "index.html"
    if not index.is_file() or not (root / "assets").is_dir():
        raise ValueError("Build the AgentOps portal before serving it.")
    app.mount("/assets", StaticFiles(directory=root / "assets"), name="portal-assets")

    @app.get("/", include_in_schema=False)
    @app.get("/{path:path}", include_in_schema=False)
    def index_page(path: str = "") -> FileResponse:
        if path and path.split("/", 1)[0] not in ROUTES:
            raise Problem(404, "not_found", "The requested resource is unavailable.")
        return FileResponse(
            index,
            headers={
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            },
        )
