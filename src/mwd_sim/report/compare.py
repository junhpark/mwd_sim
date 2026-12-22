"""Strategy comparison (docs/PHASE4.md, design 6): one scenario and a few variants of
it that differ in control mode and settings, drilled in the same rock with the same
seeds, and their operating figures side by side.

A variant is a list of changes, ``{"equipment.0.control.mode": "const_rop", ...}``:
dotted paths into the scenario as it is written, with list positions as numbers.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Annotated, Any

import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from mwd_sim.config import Scenario
from mwd_sim.report import kpi

MAX_VARIANTS = 4
BASE_NAME = "base"
# What a variant must leave alone: the rock, the holes and the random streams.
FIXED = ("geology", "pattern", "seed", "seeds", "schema_version")

Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")]


class Variant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    changes: Annotated[dict[str, Any], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self) -> Variant:
        if self.name == BASE_NAME:
            raise ValueError(f"'{BASE_NAME}' is the name of the scenario as it is")
        for path in self.changes:
            root = path.split(".", 1)[0]
            if root in FIXED:
                raise ValueError(
                    f"changes.{path}: a variant keeps the rock, the holes and the seeds "
                    f"of the base scenario ({root} cannot be changed)"
                )
        return self


class CompareSpec(BaseModel):
    """A comparison as a file of ``scenarios/compare/``: ``base`` names a preset."""

    model_config = ConfigDict(extra="forbid")

    name: Name
    base: Name
    note: str = ""
    variants: Annotated[list[Variant], Field(min_length=1, max_length=MAX_VARIANTS)]

    @model_validator(mode="after")
    def _check(self) -> CompareSpec:
        check_names(self.variants)
        return self


def check_names(variants: list[Variant]) -> None:
    names = [variant.name for variant in variants]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise ValueError(f"variants: the names {repeated} are used more than once")


def load_spec(path: str | Path) -> CompareSpec:
    return CompareSpec.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def apply_changes(raw: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """A copy of the scenario mapping with the values at the dotted paths replaced.

    A key that a mapping does not have yet is added; a list position must exist.
    Raises ValueError that starts with the path.
    """
    out = copy.deepcopy(raw)
    for path, value in changes.items():
        node: Any = out
        parts = path.split(".")
        for depth, part in enumerate(parts):
            last = depth == len(parts) - 1
            if isinstance(node, list):
                if not part.isdigit() or int(part) >= len(node):
                    raise ValueError(
                        f"{path}: there is no item {part} at {'.'.join(parts[:depth])}"
                    )
                if last:
                    node[int(part)] = copy.deepcopy(value)
                else:
                    node = node[int(part)]
            elif isinstance(node, dict):
                if last:
                    node[part] = copy.deepcopy(value)
                else:
                    node = node.setdefault(part, {})
            else:
                raise ValueError(
                    f"{path}: {'.'.join(parts[:depth])} is a value, not a mapping or a list"
                )
    return out


def variant_scenarios(
    raw: dict[str, Any], variants: list[Variant]
) -> list[tuple[str, dict[str, Any], Scenario]]:
    """The base scenario and its variants: name, changes and the validated scenario.
    Raises ValueError (or pydantic's ValidationError) for the first that is not valid;
    the caller says which."""
    check_names(variants)
    out = [(BASE_NAME, {}, Scenario.model_validate(raw))]
    for variant in variants:
        changed = apply_changes(raw, variant.changes)
        out.append((variant.name, dict(variant.changes), Scenario.model_validate(changed)))
    return out


def table(
    entries: list[
        tuple[str, dict[str, Any], dict[str, pd.DataFrame] | None, dict[str, pd.DataFrame] | None]
    ],
) -> dict[str, Any]:
    """The comparison of runs: one row per entry (name, changes, measured tables or
    None for a run that is gone, truth tables or None) with the figures of the whole
    run from ``kpi.run_kpis``; the holes that every run has; notes.

    Notes: those of the runs (the energy of a percussive method is the energy at the
    rock drill) and ``methods_differ`` where the rows do not drill the same way.
    """
    rows: list[dict[str, Any]] = []
    notes: list[str] = []
    shared: list[str] | None = None
    for name, changes, log, truth in entries:
        if log is None:
            rows.append(
                {"name": name, "changes": changes, "missing": True, "methods": None, "kpi": None}
            )
            continue
        figures = kpi.run_kpis(log, truth)
        holes = [str(hole["hole_id"]) for hole in figures["holes"]]
        shared = holes if shared is None else [h for h in shared if h in holes]
        notes += [note for note in figures["notes"] if note not in notes]
        rows.append(
            {
                "name": name,
                "changes": changes,
                "missing": False,
                "methods": sorted(
                    {str(c["method"]) for c in figures["configs"] if c.get("method")}
                ),
                "kpi": figures["run"],
            }
        )
    methods = {tuple(r["methods"]) for r in rows if not r["missing"]}
    if len(methods) > 1:
        notes.append("methods_differ")
    return {
        "metrics": [
            {"key": key, "unit": unit, "needs_truth": needs_truth}
            for key, unit, needs_truth in kpi.METRICS
        ],
        "rows": rows,
        "holes": shared or [],
        "notes": notes,
    }
