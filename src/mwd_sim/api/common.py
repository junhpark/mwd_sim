"""What the routes share: the workspace of the request and JSON without NaN."""

from __future__ import annotations

import json
from typing import Any

from fastapi import Request
from fastapi.responses import Response

from mwd_sim.store import Workspace


def workspace(request: Request) -> Workspace:
    return request.app.state.workspace


def fast_json(data: Any, status: int = 200) -> Response:
    """JSON straight from plain data: no NaN (a blank is null), no model pass over
    large column arrays."""
    text = json.dumps(data, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    return Response(text, status, media_type="application/json")
