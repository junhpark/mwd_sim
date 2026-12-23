"""The application: routers below ``/api``, one error shape, gzip and the files of
the web UI (docs/PHASE4.md, design 3)."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response

from mwd_sim import __version__
from mwd_sim.api import (
    errors,
    routes_compare,
    routes_imports,
    routes_meta,
    routes_runs,
    routes_scenarios,
    routes_sessions,
    routes_sites,
)
from mwd_sim.api.errors import ApiError
from mwd_sim.api.jobs import Jobs
from mwd_sim.api.live import Sessions
from mwd_sim.store import Workspace

API_PREFIX = "/api"
NO_BUNDLE = """<!doctype html>
<html lang="ko"><meta charset="utf-8"><title>mwd-sim</title>
<body style="font-family: system-ui, sans-serif; margin: 3rem; line-height: 1.6">
<h1>mwd-sim</h1>
<p>API는 <a href="/api/docs">/api/docs</a>에서 돌고 있습니다.
화면 묶음(<code>web/dist</code>)이 없습니다.</p>
<p>화면을 만들려면 저장소에서 다음을 실행하거나,
<code>mwd-sim serve --build</code>로 다시 시작하십시오.</p>
<pre>cd web
npm ci
npm run build</pre>
</body></html>
"""


def default_static_dir() -> Path:
    """``web/dist`` of the repository that this package was installed from."""
    return Path(__file__).resolve().parents[3] / "web" / "dist"


def create_app(workspace: Workspace | str | Path, static_dir: str | Path | None = None) -> FastAPI:
    """The server for one workspace. ``static_dir`` holds the built web UI; without
    it the API runs alone and ``/`` says how to build the UI."""
    store = workspace if isinstance(workspace, Workspace) else Workspace(workspace)
    app = FastAPI(
        title="mwd-sim",
        version=__version__,
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
        openapi_url=f"{API_PREFIX}/openapi.json",
    )
    app.state.workspace = store
    app.state.jobs = Jobs()
    app.state.previews = routes_scenarios.Previews()
    # Level 4: a time log of 4 MB packs to a fifth in 50 ms; level 9 takes 0.7 s for 5% less.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)
    errors.install(app)
    app.state.sessions = Sessions()
    for module in (
        routes_meta,
        routes_runs,
        routes_scenarios,
        routes_sessions,
        routes_sites,
        routes_compare,
        routes_imports,
    ):
        app.include_router(module.router, prefix=API_PREFIX)

    static = Path(static_dir).resolve() if static_dir is not None else None
    app.state.static_dir = static

    @app.get("/{path:path}", include_in_schema=False)
    def files(path: str, request: Request) -> Response:
        """Files of the web UI; any other path is the page itself (client routing)."""
        if path == "api" or path.startswith("api/"):
            raise ApiError(404, "not_found", f"no such API path: /{path}")
        if static is None or not (static / "index.html").is_file():
            return HTMLResponse(NO_BUNDLE)
        target = (static / path).resolve()
        if path and target.is_file() and (static == target or static in target.parents):
            return FileResponse(target)
        return FileResponse(static / "index.html")

    return app
