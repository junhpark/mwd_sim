"""Strategy comparison (docs/PHASE4.md, design 6): the base scenario and its variants
are run one after the other behind the server, and their operating figures are read
side by side. The figures come from ``report.kpi``; nothing is computed here."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from mwd_sim.api import schemas
from mwd_sim.api.common import fast_json, workspace, write_new_run
from mwd_sim.api.errors import ApiError
from mwd_sim.api.jobs import Jobs, Report
from mwd_sim.api.routes_runs import Truth
from mwd_sim.api.routes_scenarios import jobs
from mwd_sim.config import Scenario
from mwd_sim.report import compare
from mwd_sim.store import NotInStore, Workspace, slug
from mwd_sim.validation import MAX_SCENARIO_BYTES, check_scenario, parse_yaml, problems

router = APIRouter(responses=schemas.ERRORS, tags=["compare"])
Store = Annotated[Workspace, Depends(workspace)]


class CompareBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    yaml: Annotated[str, Field(max_length=MAX_SCENARIO_BYTES, description="Scenario as YAML")]
    variants: Annotated[list[compare.Variant], Field(min_length=1, max_length=compare.MAX_VARIANTS)]
    name: Annotated[str | None, Field(max_length=64)] = None  # default: the scenario name


def _examples(ws: Workspace) -> list[dict[str, Any]]:
    """The comparisons of ``compare/`` below the preset directories and the scenarios
    of the workspace. A file that is not valid is left out."""
    out: dict[str, dict[str, Any]] = {}
    for directory in [*ws.scenario_dirs, ws.scenarios_dir]:
        for path in sorted((directory / "compare").glob("*.yaml")):
            try:
                spec = compare.load_spec(path)
            except (OSError, ValueError):
                continue
            out.setdefault(spec.name, spec.model_dump())
    return list(out.values())


@router.get("/compare", response_model=schemas.CompareList)
def list_comparisons(ws: Store) -> Response:
    """The comparisons of the workspace, newest first, and the example comparisons."""
    found = []
    for compare_id in ws.list_compares():
        data = ws.read_compare(compare_id)
        found.append(
            {
                "compare_id": compare_id,
                "name": data.get("name", compare_id),
                "created_utc": data.get("created_utc"),
                "variants": [row["name"] for row in data.get("rows", [])],
            }
        )
    found.sort(key=lambda item: (item["created_utc"] or "", item["compare_id"]), reverse=True)
    return fast_json({"comparisons": found, "examples": _examples(ws)})


def _variants(
    text: str, variants: list[compare.Variant]
) -> list[tuple[str, dict[str, Any], Scenario]]:
    """The scenarios to run, or the error that says which variant is not valid."""
    check = check_scenario(text)
    if not check.ok:
        raise ApiError(
            422,
            "invalid_scenario",
            f"the scenario has {len(check.errors)} problem(s)",
            check.errors,
        )
    raw = parse_yaml(text)
    out: list[tuple[str, dict[str, Any], Scenario]] = []
    try:
        compare.check_names(variants)
    except ValueError as error:
        raise ApiError(422, "invalid_request", str(error)) from None
    for i, variant in enumerate([None, *variants]):
        name = compare.BASE_NAME if variant is None else variant.name
        changes = {} if variant is None else dict(variant.changes)
        try:
            changed = compare.apply_changes(raw, changes)
            cfg = Scenario.model_validate(changed)
            cfg.rig_configs()
        except (ValidationError, ValueError) as error:
            found = problems(error)
            errors = [{**e, "loc": f"variants.{i - 1}: {e['loc']}"} for e in found]
            raise ApiError(
                422, "invalid_scenario", f"variant '{name}' is not a valid scenario", errors
            ) from None
        out.append((name, changes, cfg))
    return out


def _compare_job(
    ws: Workspace,
    name: str,
    text: str,
    scenarios: list[tuple[str, dict[str, Any], Scenario]],
    total: int,
    report: Report,
) -> str:
    from mwd_sim.engine import run_scenario

    rows = []
    done = 0
    for variant, changes, cfg in scenarios:
        run_name = f"{name}-{variant}"
        cfg = cfg.model_copy(update={"name": run_name})
        before = done
        result = run_scenario(cfg, progress=lambda d, _t, before=before: report(before + d, total))
        done += len(result.holes)
        rows.append(
            {"name": variant, "changes": changes, "run_id": write_new_run(ws, run_name, result)}
        )
    compare_id = ws.new_compare_id(name)
    ws.save_compare(
        compare_id,
        {
            "compare_id": compare_id,
            "name": name,
            "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "yaml": text,
            "rows": rows,
        },
    )
    return compare_id


@router.post("/compare", response_model=schemas.Job, status_code=202)
def start_comparison(
    body: CompareBody, ws: Store, queue: Annotated[Jobs, Depends(jobs)]
) -> Response:
    """Run the scenario and its variants (the same rock, holes and seeds; a variant
    changes values of the scenario by dotted path). Follow the job with
    ``GET /jobs/{job_id}``; its ``result_id`` is the id of the comparison."""
    from mwd_sim.engine.run import plan_holes

    scenarios = _variants(body.yaml, body.variants)
    name = slug(body.name or scenarios[0][2].name)
    total = sum(len(plan_holes(cfg)) for _, _, cfg in scenarios)
    job = queue.submit(
        "compare",
        name,
        total,
        lambda report: _compare_job(ws, name, body.yaml, scenarios, total, report),
    )
    return fast_json(job.to_dict(), 202)


@router.get("/compare/{compare_id}", response_model=schemas.Comparison)
def comparison(compare_id: str, ws: Store, truth: Truth = False) -> Response:
    """The figures of the runs of a comparison, one row per variant (the first is the
    scenario as it is). The wear needs truth data."""
    data = ws.read_compare(compare_id)
    entries = []
    for row in data["rows"]:
        try:
            run = ws.read(row["run_id"])
        except NotInStore:
            entries.append((row["name"], row["changes"], None, None))
            continue
        entries.append((row["name"], row["changes"], run.log, run.truth if truth else None))
    table = compare.table(entries)
    for out, row in zip(table["rows"], data["rows"], strict=True):
        out["run_id"] = row["run_id"]
    return fast_json(
        {
            "compare_id": compare_id,
            "name": data.get("name", compare_id),
            "created_utc": data.get("created_utc"),
            "has_truth": truth,
            "yaml": data.get("yaml", ""),
            **table,
        }
    )
