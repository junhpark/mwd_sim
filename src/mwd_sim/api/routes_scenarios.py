"""Scenarios: presets, equipment list, validation, the rock grid of a scenario
before it is run, run jobs, download and removal of runs (docs/PHASE4.md, design 3)."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import threading
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.background import BackgroundTask

from mwd_sim.api import schemas
from mwd_sim.api.common import fast_json, workspace
from mwd_sim.api.errors import ApiError
from mwd_sim.api.jobs import Jobs, Report
from mwd_sim.config import GeologyConfig, Scenario, Seeds
from mwd_sim.report import view
from mwd_sim.store import Workspace, dump_yaml, slug
from mwd_sim.validation import (
    MAX_SCENARIO_BYTES,
    ScenarioCheck,
    check_scenario,
    config_limits,
    parse_yaml,
    problems,
)

router = APIRouter(responses=schemas.ERRORS)
Store = Annotated[Workspace, Depends(workspace)]
YamlText = Annotated[str, Field(max_length=MAX_SCENARIO_BYTES, description="Scenario as YAML")]
KEPT_PREVIEWS = 4


def jobs(request: Request) -> Jobs:
    return request.app.state.jobs


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScenarioBody(_Body):
    yaml: YamlText


class CheckBody(_Body):
    """A scenario as YAML text, or as the mapping that the form edits (one of the two)."""

    yaml: YamlText | None = None
    scenario: dict[str, Any] | None = None


class RunBody(_Body):
    yaml: YamlText
    name: Annotated[str | None, Field(max_length=64)] = None  # default: the scenario name


class SaveBody(_Body):
    yaml: YamlText


def _invalid(check: ScenarioCheck) -> ApiError:
    count = len(check.errors)
    return ApiError(422, "invalid_scenario", f"the scenario has {count} problem(s)", check.errors)


# ----------------------------------------------------------- presets, equipment


@router.get("/presets", response_model=schemas.PresetList, tags=["scenarios"])
def presets(ws: Store) -> Response:
    """Scenarios to start from: the examples and those saved in the workspace."""
    return fast_json({"presets": ws.presets()})


@router.get("/presets/{name}", response_model=schemas.Preset, tags=["scenarios"])
def preset(name: str, ws: Store) -> Response:
    """One preset: its YAML and, if it is valid, the scenario with defaults filled in."""
    text = ws.preset_text(name)
    check = check_scenario(text)
    return fast_json(
        {
            "name": name,
            "yaml": text,
            "scenario": check.cfg.to_dict() if check.cfg else None,
            "errors": check.errors,
        }
    )


@router.put("/presets/{name}", response_model=schemas.PresetInfo, tags=["scenarios"])
def save_preset(name: str, body: SaveBody, ws: Store) -> Response:
    """Keep a scenario in the workspace under a name. It then is a preset."""
    try:
        parse_yaml(body.yaml)
    except ValueError as error:
        raise ApiError(422, "invalid_scenario", str(error), problems(error)) from error
    if any(name == p["name"] and p["source"] == "preset" for p in ws.presets()):
        raise ApiError(409, "name_taken", f"'{name}' is the name of an example scenario")
    ws.save_scenario(name, body.yaml)
    return fast_json({"name": name, "source": "workspace", "note": ""})


@router.get("/equipment", response_model=schemas.EquipmentCatalog, tags=["scenarios"])
def equipment() -> Response:
    """Equipment profiles, motor options and tools for the scenario form."""
    return fast_json(view.equipment_catalog())


# -------------------------------------------------------------------- validation


@router.post("/scenarios/validate", response_model=schemas.Validation, tags=["scenarios"])
def validate(body: CheckBody) -> Response:
    """Check a scenario: problems with their field paths, or the scenario with defaults
    filled in, its number of holes and the operating limits of every configuration.

    The scenario comes as YAML text or as a mapping. The answer carries both forms as
    they were read (``yaml``, ``raw``), so that a form and a text editor can work on
    the same scenario; a mapping is written as YAML with its keys in their order."""
    if (body.yaml is None) == (body.scenario is None):
        raise ApiError(422, "invalid_request", "give either 'yaml' or 'scenario'")
    text = body.yaml if body.yaml is not None else dump_yaml(body.scenario)
    try:
        raw = parse_yaml(text)
    except ValueError:
        raw = None  # check_scenario reports why
    check = check_scenario(text)
    answer: dict[str, Any] = {
        "ok": check.ok,
        "errors": check.errors,
        "scenario": None,
        "holes": None,
        "limits": [],
        "yaml": text,
        "raw": raw,
    }
    if check.ok:
        assert check.cfg is not None and check.holes is not None and check.rigs is not None
        answer |= {
            "scenario": check.cfg.to_dict(),
            "holes": len(check.holes),
            "limits": [config_limits(rig) for rig in check.rigs],
        }
    return fast_json(answer)


# ---------------------------------------------------------------- rock preview


class Previews:
    """The last few rock grids built for a preview, by the id of their request."""

    def __init__(self) -> None:
        self._grids: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            return self._grids.get(key)

    def put(self, key: str, grid: Any) -> None:
        with self._lock:
            self._grids[key] = grid
            self._grids.move_to_end(key)
            while len(self._grids) > KEPT_PREVIEWS:
                self._grids.popitem(last=False)


def _preview_parts(text: str) -> tuple[GeologyConfig, int, list[dict[str, Any]]]:
    """Geology section, geology seed and structure list of a scenario text. Only the
    geology has to be valid: the rest of the scenario may still be in the making."""
    try:
        data = parse_yaml(text)
        if data.get("schema_version", 1 if "rigs" in data else 2) == 1:
            cfg = Scenario.model_validate(data)  # schema 1 is converted as a whole
            geology, seed = cfg.geology, cfg.seeds.geology
        else:
            geology = GeologyConfig.model_validate(data.get("geology"))
            seed = Seeds.model_validate(data.get("seeds", data.get("seed", 0))).geology
    except (ValidationError, ValueError) as error:
        found = problems(error)
        if isinstance(error, ValidationError) and error.title == "GeologyConfig":
            for item in found:
                item["loc"] = f"geology.{item['loc']}" if item["loc"] else "geology"
        raise ApiError(422, "invalid_scenario", "the geology is not valid", found) from error
    features = geology.model_dump(mode="json", by_alias=True).get("features") or []
    return geology, seed, features


@router.post(
    "/scenarios/geology-preview", response_model=schemas.GeologyPreview, tags=["scenarios"]
)
def geology_preview(body: ScenarioBody, request: Request) -> Response:
    """Build only the rock grid of a scenario (geology seed). The answer is that of
    ``GET /runs/{id}/geology`` plus ``preview_id``, under which the field arrays are
    read."""
    from mwd_sim.engine.run import geology_grid

    geology, seed, features = _preview_parts(body.yaml)
    request_key = json.dumps([geology.model_dump(mode="json"), seed], sort_keys=True)
    preview_id = hashlib.sha256(request_key.encode()).hexdigest()[:16]
    previews: Previews = request.app.state.previews
    grid = previews.get(preview_id)
    if grid is None:
        grid = geology_grid(geology, seed)
        previews.put(preview_id, grid)
    info = view.grid_info(grid, features)
    return fast_json({"preview_id": preview_id, "seed": seed, **info})


@router.get(
    "/scenarios/geology-preview/{preview_id}/{field}.bin",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
    tags=["scenarios"],
)
def geology_preview_field(preview_id: str, field: str, request: Request) -> Response:
    """One field of a preview grid as raw bytes, like ``/runs/{id}/geology/{field}.bin``."""
    grid = request.app.state.previews.get(preview_id)
    if grid is None:
        raise ApiError(404, "not_found", f"preview '{preview_id}' is gone: ask for it again")
    return Response(view.grid_field(grid, field), media_type="application/octet-stream")


# -------------------------------------------------------------------------- jobs


def _run_job(ws: Workspace, cfg: Scenario, name: str, report: Report) -> str:
    """Run a scenario into a new run directory of the workspace. The directory gets
    its name only when everything is written: a failed run leaves nothing."""
    from mwd_sim.contract.writer import write_run
    from mwd_sim.engine import run_scenario

    run_id, final = ws.new_run_dir(name)
    work = Path(tempfile.mkdtemp(prefix="job-", dir=ws.tmp_dir()))
    try:
        result = run_scenario(cfg, progress=report)
        write_run(result, work / "run", plots=False)
        final.parent.mkdir(parents=True, exist_ok=True)
        (work / "run").rename(final)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return run_id


@router.post("/runs", response_model=schemas.Job, status_code=202, tags=["runs"])
def start_run(body: RunBody, ws: Store, queue: Annotated[Jobs, Depends(jobs)]) -> Response:
    """Run a scenario behind the server. Follow it with ``GET /jobs/{job_id}``."""
    check = check_scenario(body.yaml)
    if not check.ok:
        raise _invalid(check)
    assert check.cfg is not None and check.holes is not None
    cfg, name = check.cfg, slug(body.name or check.cfg.name)
    job = queue.submit(
        "run", name, len(check.holes), lambda report: _run_job(ws, cfg, name, report)
    )
    return fast_json(job.to_dict(), 202)


@router.get("/jobs", response_model=schemas.JobList, tags=["jobs"])
def list_jobs(queue: Annotated[Jobs, Depends(jobs)]) -> Response:
    """Jobs of this server, newest first."""
    return fast_json({"jobs": queue.list()})


@router.get("/jobs/{job_id}", response_model=schemas.Job, tags=["jobs"])
def job(job_id: str, queue: Annotated[Jobs, Depends(jobs)]) -> Response:
    """State of a job: holes done of all, and the id of what it made when done."""
    found = queue.get(job_id)
    if found is None:
        raise ApiError(404, "not_found", f"job '{job_id}' is not known")
    return fast_json(found)


# ---------------------------------------------------------- download and removal


@router.get(
    "/runs/{run_id}/download",
    response_class=FileResponse,
    responses={200: {"content": {"application/zip": {}}}},
    tags=["runs"],
)
def download(run_id: str, ws: Store) -> FileResponse:
    """The run directory as a zip file."""
    directory = ws.run_dir(run_id)
    handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - removed after it is sent
        prefix="download-", suffix=".zip", dir=ws.tmp_dir(), delete=False
    )
    with handle, zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(directory.rglob("*")):
            if path.is_file() and not path.is_symlink():
                archive.write(path, Path(run_id) / path.relative_to(directory))
    return FileResponse(
        handle.name,
        media_type="application/zip",
        filename=f"{run_id}.zip",
        background=BackgroundTask(Path(handle.name).unlink, missing_ok=True),
    )


@router.delete("/runs/{run_id}", status_code=204, tags=["runs"])
def delete_run(run_id: str, ws: Store) -> Response:
    """Remove a run of the workspace. Read-only runs stay."""
    if ws.is_read_only(run_id):
        raise ApiError(
            403, "read_only", f"run '{run_id}' is read-only: it is outside the workspace"
        )
    ws.delete(run_id)
    return Response(status_code=204)
