"""Runs of the workspace: list, summary and the tables of one hole (read only).

Truth data go out only on ``truth=1``. A run without truth data answers such a request
without them and says ``has_truth: false``.
"""

from __future__ import annotations

from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse, Response

from mwd_sim.api import schemas
from mwd_sim.api.common import fast_json, workspace
from mwd_sim.api.errors import ApiError
from mwd_sim.report import console, kpi, site, view
from mwd_sim.store import Workspace
from mwd_sim.validation import check_scenario

router = APIRouter(tags=["runs"], responses=schemas.ERRORS)
Store = Annotated[Workspace, Depends(workspace)]
Truth = Annotated[bool, Query(description="Send the truth data along (1 or true)")]


@router.get("/runs", response_model=schemas.RunList)
def list_runs(ws: Store) -> Response:
    """Runs of the workspace and the read-only ones, newest first."""
    return fast_json({"runs": [run.to_dict() for run in ws.list_runs()]})


@router.get("/runs/{run_id}", response_model=schemas.RunSummary)
def run_summary(run_id: str, ws: Store) -> Response:
    """Holes, configurations, bit runs, the tables and channels of a run."""
    summary = view.run_summary(ws.read(run_id))
    return fast_json(
        {
            "run_id": run_id,
            "read_only": ws.is_read_only(run_id),
            "has_scenario": ws.scenario_text(run_id) is not None,
            **summary,
        }
    )


@router.get("/runs/{run_id}/scenario", response_class=PlainTextResponse)
def run_scenario_text(run_id: str, ws: Store) -> PlainTextResponse:
    """The scenario that the run was made from, as YAML."""
    text = ws.scenario_text(run_id)
    if text is None:
        raise ApiError(404, "not_found", f"run '{run_id}' has no scenario (an imported log)")
    return PlainTextResponse(text, media_type="application/yaml")


@router.get("/runs/{run_id}/holes/{hole_id}/interval", response_model=schemas.HoleTable)
def hole_interval(run_id: str, hole_id: str, ws: Store, truth: Truth = False) -> Response:
    """The depth log of one hole."""
    return fast_json(view.hole_interval(ws.read(run_id), hole_id, truth))


@router.get("/runs/{run_id}/holes/{hole_id}/sample", response_model=schemas.SampleTable)
def hole_sample(
    run_id: str,
    hole_id: str,
    ws: Store,
    truth: Truth = False,
    columns: Annotated[
        str | None, Query(description="Channels to send, separated by commas (default: all)")
    ] = None,
) -> Response:
    """The time log of one hole, whole; thinned above 200 000 rows (``decimated``)."""
    picked = [c for c in columns.split(",") if c] if columns else None
    return fast_json(view.hole_sample(ws.read(run_id), hole_id, picked, truth))


@router.get("/runs/{run_id}/holes/{hole_id}/events", response_model=schemas.HoleTable)
def hole_events(run_id: str, hole_id: str, ws: Store, truth: Truth = False) -> Response:
    """The events of one hole."""
    return fast_json(view.hole_events(ws.read(run_id), hole_id, truth))


@router.get("/runs/{run_id}/holes/{hole_id}/detail", response_model=schemas.IntervalDetail)
def hole_detail(
    run_id: str,
    hole_id: str,
    ws: Store,
    index: Annotated[int, Query(ge=0, description="Row of the depth log of the hole")],
    truth: Truth = False,
) -> Response:
    """One depth interval: values with their kind, configuration, bit run, quality."""
    return fast_json(view.interval_detail(ws.read(run_id), hole_id, index, truth))


@router.get("/runs/{run_id}/holes/{hole_id}/prediction", response_model=schemas.HoleTable)
def hole_prediction(run_id: str, hole_id: str, ws: Store) -> Response:
    """Rows of the ``prediction`` table of the hole, as an outside tool wrote them."""
    return fast_json(view.hole_prediction(ws.read(run_id), hole_id))


@router.get("/runs/{run_id}/paths", response_model=schemas.Paths)
def run_paths(
    run_id: str,
    ws: Store,
    channel: Annotated[str | None, Query(description="Column of the depth log")] = None,
) -> Response:
    """Hole paths for the 3D view with the values of one channel."""
    return fast_json(view.paths(ws.read(run_id), channel))


def _scenario(ws: Workspace, run_id: str) -> dict[str, Any] | None:
    text = ws.scenario_text(run_id)
    data = yaml.safe_load(text) if text else None
    return data if isinstance(data, dict) else None


def _need_truth(truth: bool, what: str) -> None:
    if not truth:
        raise ApiError(400, "truth_required", f"{what} is truth data: ask with truth=1")


@router.get("/runs/{run_id}/geology", response_model=schemas.Geology)
def run_geology(run_id: str, ws: Store, truth: Truth = False) -> Response:
    """The rock grid: origin, cell size, shape, unit names, fields and structures."""
    _need_truth(truth, "the rock grid")
    return fast_json(view.geology(ws.read(run_id), _scenario(ws, run_id)))


@router.get(
    "/runs/{run_id}/geology/{field}.bin",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def run_geology_field(run_id: str, field: str, ws: Store, truth: Truth = False) -> Response:
    """One field of the rock grid as raw bytes (little-endian, C order over
    ``[east, north, up]``; ``unit_id`` and ``is_void`` uint8, the others float32)."""
    _need_truth(truth, "the rock grid")
    return Response(
        view.geology_field(ws.read(run_id), field), media_type="application/octet-stream"
    )


@router.get("/runs/{run_id}/site", response_model=schemas.RunSite)
def run_site(run_id: str, ws: Store) -> Response:
    """The site and the rig of a run as its scenario gives them, and the gauges of
    its time log. A run without a scenario (an imported log) has no site and no rig;
    its gauges have scales from the values of the log and no bands."""
    run = ws.read(run_id)
    sample = run.log.get("sample")
    channels = [] if sample is None else [str(column) for column in sample.columns]
    text = ws.scenario_text(run_id)
    check = check_scenario(text) if text else None
    if check is None or check.cfg is None or check.rigs is None:
        # No configuration to take limits from: the scales follow the log itself.
        described: dict[str, Any] = {"site": None, "rig": None} | console.console(None, [])
        if sample is not None:
            names = [gauge[0] for gauge in console.GAUGE_CHANNELS if gauge[0] in channels]
            highs = {
                name: float(sample[name].quantile(console.LOG_SCALE_QUANTILE)) for name in names
            }
            described["gauges"] = console.log_gauges(highs)
        return fast_json(described)
    rig = check.rigs[0]
    return fast_json(site.describe(check.cfg) | console.console(rig, channels))


@router.get("/runs/{run_id}/kpi", response_model=schemas.Kpi)
def run_kpi(run_id: str, ws: Store, truth: Truth = False) -> Response:
    """Operating figures of the run, per configuration and per hole. The wear needs
    truth data; everything else is computed from the measured tables."""
    run = ws.read(run_id)
    return fast_json(kpi.run_kpis(run.log, run.truth if truth else None))
