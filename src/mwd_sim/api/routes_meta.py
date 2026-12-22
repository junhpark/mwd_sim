"""``GET /api/meta``: what the UI needs to read the tables."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from mwd_sim.api import schemas
from mwd_sim.api.common import fast_json
from mwd_sim.report import view

router = APIRouter(tags=["meta"])


@router.get("/meta", response_model=schemas.Meta)
def meta() -> Response:
    """Channel dictionary with display units, quality bits, operating states, event
    types, tracks and colours, package and contract version."""
    return fast_json(view.meta())
