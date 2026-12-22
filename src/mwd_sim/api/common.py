"""What the routes share: the workspace of the request and JSON without NaN."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import Request
from fastapi.responses import Response

from mwd_sim.store import Workspace

if TYPE_CHECKING:
    from mwd_sim.engine.run import RunResult


def workspace(request: Request) -> Workspace:
    return request.app.state.workspace


def fast_json(data: Any, status: int = 200) -> Response:
    """JSON straight from plain data: no NaN (a blank is null), no model pass over
    large column arrays."""
    text = json.dumps(data, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    return Response(text, status, media_type="application/json")


def write_new_run(ws: Workspace, name: str, result: RunResult, kind: str = "simulated") -> str:
    """Write the tables of a run into a new run directory of the workspace and return
    its id. The directory gets its name only when everything is written: a failed
    write leaves nothing."""
    from mwd_sim.contract.writer import write_run

    run_id, final = ws.new_run_dir(name)
    work = Path(tempfile.mkdtemp(prefix="job-", dir=ws.tmp_dir()))
    try:
        write_run(result, work / "run", plots=False, kind=kind)
        final.parent.mkdir(parents=True, exist_ok=True)
        (work / "run").rename(final)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return run_id
