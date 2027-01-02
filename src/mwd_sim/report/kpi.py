"""Operating figures of a run (docs/PHASE4.md, design 6): for the whole run, for every
equipment configuration and for every hole.

Everything but the wear is computed from the measured tables, so the figures of an
imported log are computed the same way. A figure that the tables cannot give is None,
not zero.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from mwd_sim.measurement.channels import WORK_COLUMNS

S_PER_H = 3600.0
J_PER_KWH = 3.6e6
INTERVENTIONS: tuple[str, ...] = ("limit", "anti_jam", "flush_only", "stop", "reentry", "fault")

# Key, unit and whether the figure needs truth data.
METRICS: tuple[tuple[str, str, bool], ...] = (
    ("new_length_m", "m", False),
    ("total_time_h", "h", False),
    ("drilling_time_h", "h", False),
    ("productivity_total_m_per_h", "m/h", False),
    ("productivity_drilling_m_per_h", "m/h", False),
    ("energy_kwh_per_m", "kWh/m", False),
    ("bit_changes", "count", False),
    ("length_per_bit_m", "m", False),
    ("n_rod_change", "count", False),
    *((f"n_{kind}", "count", False) for kind in INTERVENTIONS),
    ("clean_length_frac", "1", False),
    ("wear_per_m", "1/m", True),
)


_COUNTS = frozenset(key for key, unit, _ in METRICS if unit == "count")


def _number(value: Any) -> float | None:
    """A finite float, or None."""
    if value is None:
        return None
    value = float(value)
    return value if np.isfinite(value) else None


def _ratio(top: float | None, bottom: float | None) -> float | None:
    if top is None or bottom is None or bottom <= 0.0:
        return None
    return top / bottom


def _column(frame: pd.DataFrame | None, name: str) -> np.ndarray | None:
    """A numeric column, or None if the table or the column is missing or all blank."""
    if frame is None or name not in frame.columns:
        return None
    # ``na_value``: a blank of a nullable integer column (pandas before 2.2 raises).
    values = pd.to_numeric(frame[name], errors="coerce").to_numpy(dtype=float, na_value=np.nan)
    return values if np.isfinite(values).any() else None


def records_new_length(interval: pd.DataFrame) -> bool:
    """Whether the depth log says how much of each interval was new."""
    return _column(interval, "new_length_m") is not None


def logged_length(interval: pd.DataFrame) -> np.ndarray:
    """Length of every interval of a log that does not record ``new_length_m`` (an
    imported log): the interval length on the first pass of a hole, nothing on a
    later pass. The result names this substitute in its notes."""
    span = (interval["to_md_m"] - interval["from_md_m"]).to_numpy(dtype=float)
    # As floats, so that a blank pass is NaN (and no first pass) with every pandas.
    pass_id = interval["pass_id"].astype(float)
    first = pass_id.groupby(interval["hole_id"]).transform("min").to_numpy()
    return np.where(pass_id.to_numpy() == first, span, 0.0)


def figures(
    interval: pd.DataFrame,
    hole: pd.DataFrame | None,
    event: pd.DataFrame | None,
    tool_run: pd.DataFrame | None,
    tool_truth: pd.DataFrame | None = None,
) -> dict[str, float | int | None]:
    """The figures of design 6 for the rows given (a run, a configuration or a hole)."""
    span = (interval["to_md_m"] - interval["from_md_m"]).to_numpy(dtype=float)
    new = _column(interval, "new_length_m")
    if new is None and len(interval):
        new = logged_length(interval)
    new_length = _number(np.nansum(new)) if new is not None else None

    # Total time: end minus start of every hole; unknown if a hole has no times.
    total_s = None
    if hole is not None and len(hole) and {"t_start_s", "t_end_s"} <= set(hole.columns):
        lasted = (hole["t_end_s"] - hole["t_start_s"]).to_numpy(dtype=float)
        if np.isfinite(lasted).all():
            total_s = float(lasted.sum())
    # Drilling time: the valid time of the logger or, without it, length over rate.
    drilling_s = None
    valid = _column(interval, "t_valid_s")
    rate = _column(interval, "rop_m_s")
    if valid is not None:
        drilling_s = float(np.nansum(valid))
    elif rate is not None and new is not None:
        ok = np.isfinite(rate) & (rate > 0.0) & np.isfinite(new)
        if ok.any():
            drilling_s = float(np.sum(new[ok] / rate[ok]))

    # Energy: the work of the intervals and the work lost between them. The work of a
    # percussive rig is the energy at the rock drill (docs/DATA_CONTRACT.md §3.7).
    work = [_column(interval, name) for name in (*WORK_COLUMNS, "work_lost_J")]
    energy_j = None
    if any(values is not None for values in work[:-1]):
        energy_j = float(sum(np.nansum(values) for values in work if values is not None))

    out: dict[str, float | None] = {
        "new_length_m": new_length,
        "total_time_h": None if total_s is None else total_s / S_PER_H,
        "drilling_time_h": None if drilling_s is None else drilling_s / S_PER_H,
        "productivity_total_m_per_h": _ratio(
            new_length, None if total_s is None else total_s / S_PER_H
        ),
        "productivity_drilling_m_per_h": _ratio(
            new_length, None if drilling_s is None else drilling_s / S_PER_H
        ),
        "energy_kwh_per_m": _ratio(None if energy_j is None else energy_j / J_PER_KWH, new_length),
    }

    # Tools: a change is a bit run that ended with a reason (a worn bit taken off).
    # A table without reasons counts the runs that follow another on a configuration.
    if tool_run is not None and len(tool_run):
        runs = len(tool_run)
        if "change_reason" in tool_run.columns:
            reason = tool_run["change_reason"]
            out["bit_changes"] = float((reason.notna() & (reason != "")).sum())
        else:
            out["bit_changes"] = float(runs - tool_run["config_id"].nunique())
        drilled = _column(tool_run, "drilled_m")
        out["length_per_bit_m"] = None if drilled is None else float(np.nansum(drilled)) / runs
    else:
        out["bit_changes"] = out["length_per_bit_m"] = None

    # Rod changes and interventions: unknown without an event table, zero with one
    # that has none.
    for kind in ("rod_change", *INTERVENTIONS):
        out[f"n_{kind}"] = None if event is None else float((event["type"] == kind).sum())

    total_span = float(np.nansum(span))
    quality = _column(interval, "quality")
    if quality is None and "quality" in interval.columns and len(interval):
        quality = np.zeros(len(interval))
    out["clean_length_frac"] = (
        None
        if quality is None or total_span <= 0.0
        else float(np.nansum(span[quality == 0])) / total_span
    )

    # Wear: every bit starts new, so the growth of a run is its wear at the end.
    wear = _column(tool_truth, "wear_w_end")
    out["wear_per_m"] = _ratio(None if wear is None else float(np.nansum(wear)), new_length)
    values = {
        key: None if _number(value) is None else float(f"{float(value):.6g}")
        for key, value in out.items()
    }
    return {
        key: int(value) if value is not None and key in _COUNTS else value
        for key, value in values.items()
    }


def run_kpis(
    log: dict[str, pd.DataFrame], truth: dict[str, pd.DataFrame] | None = None
) -> dict[str, Any]:
    """Figures of a run from its tables: ``run``, ``configs`` (one per configuration)
    and ``holes`` (one per hole), with the list of metrics and their units.

    ``truth`` adds the wear; the other figures use measured data only.
    """
    interval = log["interval"]
    hole = log.get("hole")
    event = log.get("event")
    tool_run = log.get("tool_run")
    tool_truth = (truth or {}).get("tool_truth")
    rig_config = log.get("rig_config")
    methods: dict[str, Any] = {}
    if rig_config is not None and "method" in rig_config.columns:
        methods = dict(zip(rig_config["config_id"], rig_config["method"], strict=True))

    def subset(frame: pd.DataFrame | None, column: str, value: Any) -> pd.DataFrame | None:
        if frame is None or column not in frame.columns:
            return frame
        return frame[frame[column] == value]

    def truth_of(runs: pd.DataFrame | None) -> pd.DataFrame | None:
        if tool_truth is None or runs is None:
            return None
        return tool_truth[tool_truth["run_id"].isin(runs["run_id"])]

    hole_config: dict[str, Any] = {}
    if hole is not None and "config_id" in hole.columns:
        hole_config = dict(zip(hole["hole_id"], hole["config_id"], strict=True))
    elif "config_id" in interval.columns:
        first = interval.drop_duplicates("hole_id")
        hole_config = dict(zip(first["hole_id"], first["config_id"], strict=True))

    configs = []
    for config_id in dict.fromkeys(hole_config.values()):
        holes_of = [h for h, c in hole_config.items() if c == config_id]
        runs = subset(tool_run, "config_id", config_id)
        configs.append(
            {
                "config_id": config_id,
                "method": methods.get(config_id),
                "holes": len(holes_of),
                **figures(
                    interval[interval["hole_id"].isin(holes_of)],
                    None if hole is None else hole[hole["hole_id"].isin(holes_of)],
                    None if event is None else event[event["hole_id"].isin(holes_of)],
                    runs,
                    truth_of(runs),
                ),
            }
        )

    holes = []
    hole_ids = (
        list(hole["hole_id"]) if hole is not None else list(dict.fromkeys(interval["hole_id"]))
    )
    for hole_id in hole_ids:
        values = figures(
            interval[interval["hole_id"] == hole_id],
            subset(hole, "hole_id", hole_id),
            subset(event, "hole_id", hole_id),
            None,  # a bit run is not a figure of one hole
            None,
        )
        holes.append({"hole_id": hole_id, "config_id": hole_config.get(hole_id), **values})

    kinds = {m for m in methods.values() if isinstance(m, str)}
    notes = []
    if len(interval) and not records_new_length(interval):
        notes.append("length_from_interval_span")
    if kinds - {"ROTARY"}:
        # Shown wherever energies stand side by side (docs/PHASE4.md, design 6).
        notes.append("percussive_energy_at_rock_drill")
    if len(kinds) > 1:
        notes.append("mixed_methods")
    return {
        "metrics": [
            {"key": key, "unit": unit, "needs_truth": needs_truth}
            for key, unit, needs_truth in METRICS
        ],
        "has_truth": tool_truth is not None,
        "run": {
            "holes": len(hole_ids),
            **figures(interval, hole, event, tool_run, tool_truth),
        },
        "configs": configs,
        "holes": holes,
        "notes": notes,
    }
