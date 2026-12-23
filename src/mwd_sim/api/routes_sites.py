"""The site cards of the first screen (docs/PHASE5.md, design 2): the catalog of the
scenario directories with what each scenario says of itself, and the scenarios of the
workspace that a session can drill."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from mwd_sim.api import schemas
from mwd_sim.api.common import fast_json, workspace
from mwd_sim.api.errors import ApiError
from mwd_sim.catalog import CatalogError, SiteCard, find_cards
from mwd_sim.config import Scenario
from mwd_sim.report import site
from mwd_sim.store import Workspace
from mwd_sim.validation import MAX_SCENARIO_BYTES, check_scenario

router = APIRouter(responses=schemas.ERRORS, tags=["sites"])
Store = Annotated[Workspace, Depends(workspace)]


def session_problem(cfg: Scenario) -> str | None:
    """Why a session cannot drill a scenario, or None if it can."""
    if not cfg.engine.time_domain:
        return "engine.kind: a session needs the time_domain engine"
    if len(cfg.equipment) != 1:
        return f"equipment: a session takes one configuration, not {len(cfg.equipment)}"
    return None


def read_scenario(path: Path) -> tuple[Scenario | None, str | None]:
    """The scenario of a file, or the reason why it cannot be used."""
    if not path.is_file():
        return None, f"there is no scenario file {path.name}"
    if path.stat().st_size > MAX_SCENARIO_BYTES:
        return None, f"{path.name} is larger than {MAX_SCENARIO_BYTES} bytes"
    check = check_scenario(path.read_text(encoding="utf-8"))
    if not check.ok or check.cfg is None:
        first = check.errors[0] if check.errors else {"loc": "", "msg": "not valid"}
        return None, f"{path.name}: {first['loc']}: {first['msg']}"
    return check.cfg, session_problem(check.cfg)


def cards(ws: Workspace) -> list[tuple[SiteCard, Path]]:
    try:
        return find_cards(ws.scenario_dirs)
    except CatalogError as error:
        raise ApiError(422, "invalid_catalog", str(error)) from None


def card(ws: Workspace, site_id: str) -> tuple[SiteCard, Scenario]:
    """The card of an id and its scenario, ready for a session."""
    for found, path in cards(ws):
        if found.id == site_id:
            cfg, problem = read_scenario(path)
            if cfg is None or problem is not None:
                raise ApiError(422, "invalid_scenario", problem or "the scenario is not valid")
            return found, cfg
    raise ApiError(404, "not_found", f"no such site: {site_id}")


def _card(found: SiteCard, path: Path) -> dict[str, Any]:
    cfg, problem = read_scenario(path)
    return {
        "id": found.id,
        "scenario": path.stem,
        "title": found.title,
        "summary": found.summary,
        "watch": found.watch,
        "speed": found.speed,
        "problem": problem,
        "values": site.card_values(cfg) if cfg is not None else None,
    }


@router.get("/sites", response_model=schemas.Sites)
def sites(ws: Store) -> Response:
    """The site cards, each with what its scenario says (method, kind of rig and of
    site, holes), and the scenarios of the workspace that a session can drill."""
    own = []
    for preset in ws.presets():
        if preset["source"] != "workspace":
            continue
        cfg, problem = read_scenario(ws.preset_path(preset["name"]))
        if cfg is not None and problem is None:
            own.append(
                {"name": preset["name"], "note": preset["note"], "values": site.card_values(cfg)}
            )
    return fast_json({"sites": [_card(found, path) for found, path in cards(ws)], "scenarios": own})
