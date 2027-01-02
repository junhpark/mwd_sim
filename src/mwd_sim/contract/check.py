"""Checker for a log in the form of the data contract (``mwd-sim check``).

The checker reads measured tables only (``log/``), so it works the same on simulator
output and on imported logs. It reports

- findings: problems of the tables, by check and by hole, as errors or warnings;
- the quality bits that follow from the measured data alone
  (docs/DATA_CONTRACT.md §6: bits 1, 2, 4, 8, 16, 256, 1024), which ``--write`` puts
  into the ``quality`` column.

The rules for bits 4, 16, 256 and 1024 are the functions of ``measurement/quality.py``
that the simulator's logger uses as well.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd

from mwd_sim.contract import tables
from mwd_sim.contract.reader import RunData, read_run
from mwd_sim.contract.writer import write_table
from mwd_sim.measurement import quality as q
from mwd_sim.measurement.channels import CHANNELS, MEASURED_ORDER, SENSOR_CHANNELS
from mwd_sim.measurement.logger import depth_jump_flags, depth_step_limit_m

Severity = Literal["error", "warning"]

REQUIRED_TABLES: tuple[str, ...] = ("rig_config", "hole", "interval")
DEPTH_TOL_M = 1.0e-6
# Plausibility limits for a column stored in the wrong unit (docs/DATA_CONTRACT.md §9).
# A working pressure is far above 0.1 bar; a pressure column whose typical value is
# below that was most likely written in bar or MPa. A penetration rate above 0.5 m/s
# (30 m/min) was most likely written in m/min.
MIN_TYPICAL_PRESSURE_PA = 1.0e4
MAX_TYPICAL_RATE_M_S = 0.5


@dataclass(frozen=True)
class Finding:
    check: str
    severity: Severity
    table: str
    count: int
    message: str
    hole_id: str | None = None


@dataclass(frozen=True)
class CheckReport:
    """Result of a check. ``quality`` holds the recomputed ``quality`` word and
    ``qfrac_*`` columns for the rows of the depth log (None without a depth log)."""

    rows: dict[str, int]
    findings: tuple[Finding, ...]
    quality: pd.DataFrame | None = None
    quality_changed: int = 0
    bit_counts: dict[int, tuple[int, int]] = field(default_factory=dict)  # intervals, holes

    @property
    def errors(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.severity == "error")

    @property
    def warnings(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.severity == "warning")

    @property
    def ok(self) -> bool:
        return not self.errors

    def count(self, check: str) -> int:
        return sum(f.count for f in self.findings if f.check == check)

    def summary(self) -> pd.DataFrame:
        """Count per check and message: ``check``, ``severity``, ``table``, ``count``,
        ``holes``, ``message``."""
        columns = ["check", "severity", "table", "count", "holes", "message"]
        groups: dict[tuple[str, str, str, str], list[Finding]] = {}
        for f in self.findings:
            groups.setdefault((f.check, f.severity, f.table, f.message), []).append(f)
        rows = [
            {
                "check": check,
                "severity": severity,
                "table": table,
                "count": sum(f.count for f in own),
                "holes": len({f.hole_id for f in own if f.hole_id is not None}),
                "message": message,
            }
            for (check, severity, table, message), own in groups.items()
        ]
        return pd.DataFrame(rows, columns=columns)

    def by_hole(self) -> pd.DataFrame:
        """Count per hole (rows) and check (columns), holes with findings only."""
        rows = [
            {"hole_id": f.hole_id, "check": f.check, "count": f.count}
            for f in self.findings
            if f.hole_id is not None
        ]
        if not rows:
            return pd.DataFrame(index=pd.Index([], name="hole_id"))
        table = pd.DataFrame(rows).pivot_table(
            index="hole_id", columns="check", values="count", aggfunc="sum", fill_value=0
        )
        table.columns.name = None
        return table.astype(int)

    def format(self, max_holes: int | None = 20) -> str:
        """Text report: tables, findings per check and per hole, quality bits."""
        lines = ["tables: " + ", ".join(f"{name} {n}" for name, n in self.rows.items())]
        summary = self.summary()
        if len(summary):
            lines += ["", "findings by check", summary.to_string(index=False, justify="left")]
            by_hole = self.by_hole()
            if len(by_hole):
                shown = by_hole if max_holes is None else by_hole.head(max_holes)
                lines += ["", "findings by hole", shown.to_string()]
                if len(shown) < len(by_hole):
                    lines.append(f"... and {len(by_hole) - len(shown)} more holes (--all-holes)")
        else:
            lines += ["", "findings: none"]
        if self.bit_counts:
            lines += ["", "quality bits from the measured data"]
            lines.append(f"{'bit':>5}  {'name':<20}{'intervals':>10}{'holes':>7}")
            for bit, (n_rows, n_holes) in self.bit_counts.items():
                lines.append(f"{bit:>5}  {q.BIT_NAMES[bit]:<20}{n_rows:>10}{n_holes:>7}")
            lines.append(
                f"quality column: {self.quality_changed} rows differ from the stored word"
                + (" (update with --write)" if self.quality_changed else "")
            )
        n_errors = sum(f.count for f in self.errors)
        n_warnings = sum(f.count for f in self.warnings)
        lines += ["", f"result: {n_errors} error(s), {n_warnings} warning(s)"]
        return "\n".join(lines)


class _Collector:
    def __init__(self) -> None:
        self.findings: list[Finding] = []

    def add(
        self,
        check: str,
        severity: Severity,
        table: str,
        count: int,
        message: str,
        hole_id: Any = None,
    ) -> None:
        if count > 0:
            hole = None if hole_id is None or pd.isna(hole_id) else str(hole_id)
            self.findings.append(Finding(check, severity, table, int(count), message, hole))

    def add_by_hole(
        self,
        check: str,
        severity: Severity,
        table: str,
        flags: np.ndarray,
        holes: np.ndarray,
        message: str,
    ) -> None:
        """One finding per hole with a flagged row."""
        flags = np.asarray(flags, dtype=bool)
        if not flags.any():
            return
        counts = pd.Series(flags).groupby(pd.Series(holes), sort=False, dropna=False).sum()
        for hole_id, count in counts.items():
            self.add(check, severity, table, int(count), message, hole_id)


# ------------------------------------------------------------------ table checks


def _check_schemas(log: dict[str, pd.DataFrame], out: _Collector) -> None:
    for name in REQUIRED_TABLES:
        if name not in log:
            out.add("table", "error", name, 1, f"required table '{name}' is missing")
    for name, frame in log.items():
        for problem in tables.validate(name, frame, check_key=False):
            out.add("schema", "error", name, 1, problem)


def _duplicates(name: str, frame: pd.DataFrame) -> np.ndarray:
    key = [k for k in tables.SCHEMAS[name].key if k in frame.columns]
    if len(key) < len(tables.SCHEMAS[name].key) or frame.empty:
        return np.zeros(len(frame), dtype=bool)
    return frame.duplicated(key, keep="first").to_numpy()


def _check_duplicates(log: dict[str, pd.DataFrame], out: _Collector) -> None:
    for name, frame in log.items():
        flags = _duplicates(name, frame)
        message = f"rows repeat the key {tables.SCHEMAS[name].key}"
        if "hole_id" in frame.columns:
            out.add_by_hole("duplicate", "error", name, flags, frame["hole_id"].to_numpy(), message)
        else:
            out.add("duplicate", "error", name, int(flags.sum()), message)


def _check_references(log: dict[str, pd.DataFrame], out: _Collector) -> None:
    links = (
        ("interval", "hole_id", "hole"),
        ("interval", "config_id", "rig_config"),
        ("interval", "run_id", "tool_run"),
        ("hole", "config_id", "rig_config"),
        ("event", "hole_id", "hole"),
        ("survey", "hole_id", "hole"),
        ("tool_run", "config_id", "rig_config"),
        ("label", "hole_id", "hole"),
        ("sample", "hole_id", "hole"),
    )
    for table, column, parent in links:
        if table not in log or parent not in log:
            continue
        frame, known = log[table], log[parent]
        if column not in frame.columns or column not in known.columns:
            continue
        values = frame[column]
        missing = (values.notna() & ~values.isin(set(known[column].dropna()))).to_numpy()
        message = f"{column} is not in table '{parent}'"
        holes = frame["hole_id"].to_numpy() if "hole_id" in frame.columns else None
        if holes is None:
            out.add("reference", "error", table, int(missing.sum()), message)
        else:
            out.add_by_hole("reference", "error", table, missing, holes, message)


# ------------------------------------------------------------ units and ranges


def _floats(values: pd.Series) -> np.ndarray:
    """A numeric column as floats, a blank as NaN. The integer columns of the contract
    are nullable; pandas before 2.2 does not turn their blanks into NaN by itself."""
    return values.to_numpy(dtype=float, na_value=np.nan)


def _numeric(frame: pd.DataFrame, name: str) -> np.ndarray | None:
    if name not in frame.columns:
        return None
    return _floats(pd.to_numeric(frame[name], errors="coerce"))


def _check_units(interval: pd.DataFrame, out: _Collector) -> None:
    """Columns whose typical value does not fit the stored unit, hole by hole."""
    holes = interval["hole_id"] if "hole_id" in interval.columns else None
    if holes is None:
        return
    for name in ("rop_m_s", *SENSOR_CHANNELS):
        values = _numeric(interval, name)
        if values is None:
            continue
        unit = CHANNELS[name].unit
        positive = pd.Series(np.where(values > 0, values, np.nan))
        typical = positive.groupby(holes.to_numpy(), sort=False).median()
        counts = positive.notna().groupby(holes.to_numpy(), sort=False).sum()
        if unit in ("Pa_g", "Pa_abs"):
            wrong = typical < MIN_TYPICAL_PRESSURE_PA
            message = f"{name}: typical value below 0.1 bar; the column is stored in Pa"
        elif unit == "m/s":
            wrong = typical > MAX_TYPICAL_RATE_M_S
            message = f"{name}: typical value above 30 m/min; the column is stored in m/s"
        else:
            continue
        for hole_id in typical.index[wrong.to_numpy()]:
            out.add("unit", "error", "interval", int(counts[hole_id]), message, hole_id)


def sensor_ranges(
    rig_documents: dict[str, dict[str, Any]],
) -> dict[str, dict[str, tuple[float, float]]]:
    """Sensor range of each channel by ``config_id`` from the configuration documents."""
    out: dict[str, dict[str, tuple[float, float]]] = {}
    for config_id, document in rig_documents.items():
        channels = (document or {}).get("channels") or {}
        ranges = {}
        for name, spec in channels.items():
            limits = (spec or {}).get("range")
            if limits is not None and len(limits) == 2:
                ranges[name] = (float(limits[0]), float(limits[1]))
        out[config_id] = ranges
    return out


def _check_ranges(
    log: dict[str, pd.DataFrame],
    ranges: dict[str, dict[str, tuple[float, float]]],
    out: _Collector,
) -> None:
    interval = log.get("interval")
    if interval is not None and {"hole_id", "config_id"} <= set(interval.columns):
        holes = interval["hole_id"].to_numpy()
        config = interval["config_id"].to_numpy()
        for config_id, channels in ranges.items():
            rows = config == config_id
            for name, (low, high) in channels.items():
                values = _numeric(interval, name)
                if values is None:
                    continue
                outside = rows & ((values < low) | (values > high))
                message = f"{name}: value outside the sensor range of the configuration"
                out.add_by_hole("range", "warning", "interval", outside, holes, message)
        # Values with a range by definition.
        fractions = [c for c in interval.columns if c.startswith("qfrac_")] + ["missing_frac"]
        for name in fractions:
            values = _numeric(interval, name)
            if values is not None:
                bad = (values < 0) | (values > 1)
                out.add_by_hole("range", "error", "interval", bad, holes, f"{name}: outside 0 to 1")
        new = _numeric(interval, "new_length_m")
        span = _span(interval)
        if new is not None and span is not None:
            bad = (new < -DEPTH_TOL_M) | (new > span + DEPTH_TOL_M)
            message = "new_length_m: negative or longer than the interval"
            out.add_by_hole("range", "error", "interval", bad, holes, message)
    angles = (
        ("survey", "theta_deg", 0.0, 180.0, True),
        ("survey", "az_deg", 0.0, 360.0, False),
        ("hole", "plan_theta_deg", 0.0, 180.0, True),
        ("hole", "plan_az_deg", 0.0, 360.0, False),
    )
    for table, name, low, high, closed in angles:
        frame = log.get(table)
        values = None if frame is None else _numeric(frame, name)
        if values is None or frame is None or "hole_id" not in frame.columns:
            continue
        bad = (values < low) | ((values > high) if closed else (values >= high))
        message = f"{name}: outside {low:g} to {high:g} deg"
        out.add_by_hole("range", "error", table, bad, frame["hole_id"].to_numpy(), message)


# ------------------------------------------------------------- time and depth


def _clock_reset_holes(log: dict[str, pd.DataFrame], out: _Collector) -> set[str]:
    """Holes whose times go backwards: in the hole table (per configuration, in drilling
    order) or in the event table (per hole, in event order)."""
    affected: set[str] = set()
    hole = log.get("hole")
    if hole is not None and {"hole_id", "t_start_s", "t_end_s"} <= set(hole.columns):
        frame = hole.copy()
        frame["_row"] = np.arange(len(frame))
        sort = ["order", "_row"] if "order" in frame.columns else ["_row"]
        group = frame["config_id"] if "config_id" in frame.columns else pd.Series(0, frame.index)
        for _, own in frame.groupby(group.to_numpy(), sort=False, dropna=False):
            own = own.sort_values(sort)
            start = own["t_start_s"].to_numpy(dtype=float)
            end = own["t_end_s"].to_numpy(dtype=float)
            latest = np.fmax.accumulate(np.where(np.isnan(end), start, end))
            before = np.concatenate([[np.nan], latest[:-1]])
            reset = (end < start) | (start < before)
            for hole_id in own["hole_id"].to_numpy()[reset]:
                affected.add(str(hole_id))
                out.add(
                    "clock_reset",
                    "error",
                    "hole",
                    1,
                    "a hole starts before the previous hole of its configuration ended, "
                    "or ends before it starts",
                    hole_id,
                )
    event = log.get("event")
    if event is not None and {"hole_id", "t_start_s"} <= set(event.columns):
        start = event["t_start_s"].to_numpy(dtype=float)
        end = (
            event["t_end_s"].to_numpy(dtype=float)
            if "t_end_s" in event.columns
            else np.full(len(event), np.nan)
        )
        holes = event["hole_id"].to_numpy()
        previous = event.groupby("hole_id", sort=False)["t_start_s"].shift().to_numpy(dtype=float)
        reset = (start < previous) | (end < start)
        out.add_by_hole(
            "clock_reset", "error", "event", reset, holes, "event times go backwards in a hole"
        )
        affected |= {str(h) for h in holes[reset]}
    run = log.get("tool_run")
    if run is not None and {"t_start_s", "t_end_s"} <= set(run.columns):
        reset = (run["t_end_s"] < run["t_start_s"]).to_numpy()
        out.add("clock_reset", "error", "tool_run", int(reset.sum()), "a run ends before it starts")
    return affected


def _span(interval: pd.DataFrame) -> np.ndarray | None:
    start, end = _numeric(interval, "from_md_m"), _numeric(interval, "to_md_m")
    return None if start is None or end is None else end - start


def _depth_flags(interval: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Rows after missing intervals (sequence gap) and rows whose depth overlaps the
    previous row or runs backwards (depth jump), within each hole and pass.

    Row order is the sequence of the log. Repeated keys are judged by the duplicate
    check and are skipped here.
    """
    n = len(interval)
    gap = np.zeros(n, dtype=bool)
    jump = np.zeros(n, dtype=bool)
    span = _span(interval)
    if span is None or "hole_id" not in interval.columns or n == 0:
        return gap, jump
    keep = ~_duplicates("interval", interval)
    frame = interval.loc[keep]
    start = frame["from_md_m"].to_numpy(dtype=float)
    keys = [frame["hole_id"]] + ([frame["pass_id"]] if "pass_id" in frame.columns else [])
    previous_end = frame.groupby(keys, sort=False, dropna=False)["to_md_m"].shift()
    previous_end = previous_end.to_numpy(dtype=float)
    index = np.flatnonzero(keep)
    gap[index] = start > previous_end + DEPTH_TOL_M
    jump[index] = (start < previous_end - DEPTH_TOL_M) | (span[index] <= 0)
    return gap, jump


def _reentry(interval: pd.DataFrame) -> np.ndarray:
    """Rows of a later pass inside the depth that an earlier pass already reached."""
    n = len(interval)
    if not {"hole_id", "pass_id", "from_md_m", "to_md_m"} <= set(interval.columns) or n == 0:
        return np.zeros(n, dtype=bool)
    reached = interval.groupby(["hole_id", "pass_id"], sort=True)["to_md_m"].max()
    deepest_before = reached.groupby(level="hole_id").transform(
        lambda s: s.cummax().shift(fill_value=-np.inf)
    )
    keys = pd.MultiIndex.from_frame(interval[["hole_id", "pass_id"]])
    before = deepest_before.reindex(keys).to_numpy(dtype=float)
    return interval["from_md_m"].to_numpy(dtype=float) < before - DEPTH_TOL_M


def _event_sequence(log: dict[str, pd.DataFrame], out: _Collector) -> None:
    event = log.get("event")
    if event is None or "event_id" not in event.columns or len(event) < 2:
        return
    ids = np.sort(pd.to_numeric(event["event_id"], errors="coerce").dropna().unique())
    missing = int(np.sum(np.diff(ids) - 1)) if len(ids) > 1 else 0
    out.add("sequence_gap", "error", "event", missing, "event_id values are missing")


# -------------------------------------------------------------------- time log


@dataclass(frozen=True)
class SampleFlags:
    """What the time log says about each sample (rows of ``sample``)."""

    clock_reset_holes: set[str]
    depth_error: np.ndarray
    saturated: np.ndarray


def _sample_config(log: dict[str, pd.DataFrame]) -> np.ndarray:
    """``config_id`` of each sample through the hole table (None where unknown)."""
    sample = log["sample"]
    hole = log.get("hole")
    if hole is None or not {"hole_id", "config_id"} <= set(hole.columns):
        return np.full(len(sample), None, dtype=object)
    lookup = dict(zip(hole["hole_id"], hole["config_id"], strict=True))
    return sample["hole_id"].map(lookup).to_numpy(dtype=object)


def _depth_rule(document: dict[str, Any] | None, period_s: float) -> tuple[float, float] | None:
    """Step limit and resolution of the depth sensor of a configuration, or None if its
    document does not give the feed speed limit."""
    limits = (document or {}).get("limits") or {}
    speed = limits.get("feed_speed_max_m_s")
    if speed is None or not np.isfinite(period_s) or period_s <= 0:
        return None
    channel = ((document or {}).get("channels") or {}).get("md_m") or {}
    resolution = float(channel.get("resolution") or 0.0)
    return depth_step_limit_m(float(speed), period_s, resolution), resolution


def _check_samples(
    log: dict[str, pd.DataFrame],
    rig_documents: dict[str, dict[str, Any]],
    ranges: dict[str, dict[str, tuple[float, float]]],
    out: _Collector,
) -> SampleFlags | None:
    """Checks of the time log (docs/DATA_CONTRACT.md §9): the clock, the sequence number
    and the depth of the samples, hole by hole in row order."""
    sample = log.get("sample")
    needed = {"hole_id", "t_s", "seq", "md_m", "bottom_m"}
    if sample is None or not needed <= set(sample.columns) or sample.empty:
        return None
    n = len(sample)
    holes = sample["hole_id"].to_numpy()
    by_hole = sample.groupby("hole_id", sort=False)
    time_step = by_hole["t_s"].diff().to_numpy(dtype=float)
    reset = time_step < 0
    out.add_by_hole("clock_reset", "error", "sample", reset, holes, "t_s goes backwards in a hole")
    reset_holes = {str(h) for h in holes[reset]}

    config = _sample_config(log)
    seq = pd.to_numeric(sample["seq"], errors="coerce")
    # The first sample of a configuration has no step: a blank of a nullable column.
    seq_step = _floats(seq.groupby(pd.Series(config).fillna("").to_numpy(), sort=False).diff())
    out.add_by_hole(
        "sequence_gap", "error", "sample", seq_step > 1, holes, "seq values are missing"
    )
    out.add_by_hole(
        "duplicate", "error", "sample", seq_step <= 0, holes, "seq repeats or goes backwards"
    )

    bottom_step = by_hole["bottom_m"].diff().to_numpy(dtype=float)
    out.add_by_hole(
        "bottom_decrease",
        "error",
        "sample",
        bottom_step < -DEPTH_TOL_M,
        holes,
        "bottom_m decreases in a hole",
    )

    depth_error = np.zeros(n, dtype=bool)
    saturated = np.zeros(n, dtype=bool)
    md = sample["md_m"].to_numpy(dtype=float)
    channels: dict[str, np.ndarray] = {}
    for index in by_hole.indices.values():
        config_id = config[index[0]]
        steps = time_step[index]
        period = float(np.nanmedian(steps[steps > 0])) if np.any(steps > 0) else float("nan")
        rule = _depth_rule(rig_documents.get(config_id), period)
        if rule is not None:
            depth_error[index] = depth_jump_flags(md[index], *rule)
        for name, (_, high) in ranges.get(config_id, {}).items():
            if name in sample.columns and name != "md_m":
                if name not in channels:
                    channels[name] = _floats(sample[name])
                saturated[index] |= channels[name][index] >= high
    out.add_by_hole(
        "depth_jump",
        "warning",
        "sample",
        depth_error,
        holes,
        "md_m changes by more than the feed speed limit allows in one sample",
    )
    return SampleFlags(reset_holes, depth_error, saturated)


def _interval_rows(interval: pd.DataFrame, sample: pd.DataFrame, flags: np.ndarray) -> np.ndarray:
    """Depth intervals that hold a flagged sample: same hole and pass, by the rule of
    the logger (``DepthAggregator``). A sample covers the depth from ``bottom_m`` of
    the sample before it to its own; it belongs to the interval that holds its start
    and to every interval that it moves into. A sample that ends on a boundary does
    not reach the next interval; the last interval of a pass takes its end too."""
    out = np.zeros(len(interval), dtype=bool)
    if not flags.any() or interval.empty:
        return out
    keys = ["hole_id", "pass_id"]
    if not set(keys) <= set(interval.columns) or not set(keys) <= set(sample.columns):
        return out
    groups = interval.groupby(keys, sort=False).indices
    before = sample.groupby(keys, sort=False)["bottom_m"].shift()
    flagged = sample.loc[flags, [*keys, "bottom_m"]].assign(before=before[flags])
    start = interval["from_md_m"].to_numpy(dtype=float)
    end = interval["to_md_m"].to_numpy(dtype=float)
    for key, own in flagged.groupby(keys, sort=False):
        rows = groups.get(key)
        if rows is None:
            continue
        order = rows[np.argsort(start[rows], kind="stable")]
        bottom = own["bottom_m"].to_numpy(dtype=float)
        first = own["before"].to_numpy(dtype=float)
        first = np.where(np.isnan(first), bottom, np.minimum(first, bottom))
        last = len(order) - 1
        low = np.searchsorted(start[order], first + DEPTH_TOL_M, side="right") - 1
        high = np.searchsorted(start[order], bottom - DEPTH_TOL_M, side="right") - 1
        low = np.clip(low, 0, last)
        high = np.clip(np.maximum(high, low), 0, last)
        inside = (bottom >= start[order[low]] - DEPTH_TOL_M) & (
            first <= end[order[high]] + DEPTH_TOL_M
        )
        for a, b in zip(low[inside], high[inside], strict=True):
            out[order[a : b + 1]] = True
    return out


# ------------------------------------------------------------------ quality bits


def quality_fractions(
    log: dict[str, pd.DataFrame],
    ranges: dict[str, dict[str, tuple[float, float]]],
    clock_reset_holes: set[str] | None = None,
    samples: SampleFlags | None = None,
) -> tuple[dict[int, np.ndarray], dict[int, np.ndarray]]:
    """Fraction of each interval under each checkable bit, and which rows are decided.

    Saturation (bit 16) needs the sensor ranges of the configuration; rows of a
    configuration without them stay undecided and keep their stored value.

    In a hole with a time log, a depth error (bit 2) or a saturated channel (bit 16)
    lasts for single samples: the mean of the interval need not show it. For these holes
    the checker only adds the two bits, from the interval and from the samples, and
    leaves the stored ones as they are.
    """
    interval = log["interval"]
    n = len(interval)
    bit = q.QualityBit
    all_rows = np.ones(n, dtype=bool)
    _, jump = _depth_flags(interval)
    holes = interval["hole_id"].astype(str)
    survey = log.get("survey")
    surveyed = (
        set() if survey is None or "hole_id" not in survey.columns else set(survey["hole_id"])
    )
    measured = [name for name in MEASURED_ORDER if name in interval.columns]
    has_position = {"e_m", "n_m", "u_m"} <= set(interval.columns)
    fractions: dict[int, np.ndarray] = {
        int(bit.TIME_ERROR): holes.isin(clock_reset_holes or set()).to_numpy().astype(float),
        int(bit.DEPTH_ERROR): jump.astype(float),
        int(bit.REENTRY): _reentry(interval).astype(float),
        int(bit.LONG_GAP): q.long_gap(interval, measured).astype(float),
        int(bit.POSITION_UNCERTAIN): (
            q.position_uncertain(interval, surveyed) if has_position else all_rows
        ).astype(float),
    }
    decided = {value: all_rows for value in fractions}
    if {"from_md_m", "to_md_m", "new_length_m"} <= set(interval.columns):
        fractions[int(bit.NON_DRILLING)] = q.non_drilling_fraction(interval)
        decided[int(bit.NON_DRILLING)] = interval["new_length_m"].notna().to_numpy()
    if "config_id" in interval.columns:
        fractions[int(bit.SATURATED)] = q.saturated(interval, ranges).astype(float)
        decided[int(bit.SATURATED)] = (
            interval["config_id"].isin([c for c, r in ranges.items() if r]).to_numpy()
        )
    sample = log.get("sample")
    if samples is not None and sample is not None:
        timed = holes.isin(set(sample["hole_id"].astype(str))).to_numpy()
        stored = (
            pd.to_numeric(interval["quality"], errors="coerce").fillna(0).to_numpy(dtype=np.int64)
            if "quality" in interval.columns
            else np.zeros(n, dtype=np.int64)
        )
        found = {
            int(bit.DEPTH_ERROR): _interval_rows(interval, sample, samples.depth_error),
            int(bit.SATURATED): _interval_rows(interval, sample, samples.saturated),
        }
        for value, rows in found.items():
            computed = np.maximum(fractions.get(value, np.zeros(n)), rows.astype(float))
            before = decided.get(value, np.zeros(n, dtype=bool))
            new = (computed > 0) & ((stored & value) == 0)
            fractions[value] = computed
            decided[value] = np.where(timed, new, before)
    return fractions, decided


def merged_quality(
    interval: pd.DataFrame, fractions: dict[int, np.ndarray], decided: dict[int, np.ndarray]
) -> pd.DataFrame:
    """``quality`` and ``qfrac_*`` columns with the decided bits replaced by the computed
    ones. Bits that the measured data cannot decide keep their stored value."""
    n = len(interval)
    stored = (
        pd.to_numeric(interval["quality"], errors="coerce").fillna(0).to_numpy(dtype=np.int64)
        if "quality" in interval.columns
        else np.zeros(n, dtype=np.int64)
    )
    out = pd.DataFrame(index=interval.index)
    word = stored.copy()
    for value in q.LOGGER_BITS:
        column = q.qfrac_column(value)
        old = (
            pd.to_numeric(interval[column], errors="coerce").fillna(0.0).to_numpy(dtype=float)
            if column in interval.columns
            else ((stored & value) != 0).astype(float)
        )
        if value in fractions:
            rows = decided[value]
            new = np.where(rows, fractions[value], old)
            word = np.where(rows, (word & ~value) | np.where(new > 0, value, 0), word)
        else:
            new = old
        out[column] = new
    out.insert(0, "quality", word)
    return out


# ------------------------------------------------------------------------ entry


def _check_prediction(
    prediction: pd.DataFrame, log: dict[str, pd.DataFrame], out: _Collector
) -> None:
    """The format of a ``prediction`` table (docs/DATA_CONTRACT.md §3.9) and its holes.
    The values are not judged: the table belongs to the tool that wrote it."""
    for problem in tables.validate("prediction", prediction, check_key=True):
        out.add("schema", "error", "prediction", 1, problem)
    hole = log.get("hole")
    if hole is not None and "hole_id" in hole.columns and "hole_id" in prediction.columns:
        unknown = ~prediction["hole_id"].isin(hole["hole_id"])
        if unknown.any():
            names = sorted(prediction["hole_id"][unknown].dropna().unique())[:5]
            out.add(
                "reference",
                "error",
                "prediction",
                int(unknown.sum()),
                f"hole_id not in the hole table: {', '.join(map(str, names))}",
            )


def check_log(
    log: dict[str, pd.DataFrame],
    rig_documents: dict[str, dict[str, Any]] | None = None,
    prediction: pd.DataFrame | None = None,
) -> CheckReport:
    """Check the measured tables of a run and, if given, the format of its
    ``prediction`` table."""
    out = _Collector()
    rows = {name: len(frame) for name, frame in log.items()}
    ranges = sensor_ranges(rig_documents or {})
    _check_schemas(log, out)
    if prediction is not None:
        rows["prediction"] = len(prediction)
        _check_prediction(prediction, log, out)
    _check_duplicates(log, out)
    _check_references(log, out)
    _check_ranges(log, ranges, out)
    reset_holes = _clock_reset_holes(log, out)
    _event_sequence(log, out)
    samples = _check_samples(log, rig_documents or {}, ranges, out)
    if samples is not None:
        reset_holes |= samples.clock_reset_holes

    interval = log.get("interval")
    usable = interval is not None and {"hole_id", "from_md_m", "to_md_m"} <= set(interval.columns)
    if interval is None or not usable:
        return CheckReport(rows=rows, findings=tuple(out.findings))

    holes = interval["hole_id"].to_numpy()
    _check_units(interval, out)
    gap, jump = _depth_flags(interval)
    out.add_by_hole(
        "sequence_gap", "error", "interval", gap, holes, "depth intervals are missing in a hole"
    )
    out.add_by_hole(
        "depth_jump",
        "error",
        "interval",
        jump,
        holes,
        "an interval overlaps the previous one, runs backwards or has no length",
    )
    fractions, decided = quality_fractions(log, ranges, reset_holes, samples)
    long_gap = fractions[int(q.QualityBit.LONG_GAP)] > 0
    out.add_by_hole(
        "long_gap",
        "warning",
        "interval",
        long_gap,
        holes,
        f"a channel is blank over {q.LONG_GAP_INTERVALS} or more intervals in a row",
    )

    quality = merged_quality(interval, fractions, decided)
    stored = (
        pd.to_numeric(interval["quality"], errors="coerce").fillna(-1).to_numpy(dtype=np.int64)
        if "quality" in interval.columns
        else np.full(len(interval), -1, dtype=np.int64)
    )
    changed = int(np.sum(stored != quality["quality"].to_numpy()))
    bit_counts = {}
    for value in q.CHECKABLE_BITS:
        if value in fractions:
            flagged = (fractions[value] > 0) & decided[value]
            bit_counts[value] = (int(flagged.sum()), int(pd.Series(holes[flagged]).nunique()))
    return CheckReport(
        rows=rows,
        findings=tuple(out.findings),
        quality=quality,
        quality_changed=changed,
        bit_counts=bit_counts,
    )


def check_run(root: str | Path) -> tuple[RunData, CheckReport]:
    """Read a run directory (or its ``log/`` directory) and check it."""
    data = read_run(root)
    return data, check_log(data.log, data.rig_documents, data.prediction)


def write_quality(data: RunData, report: CheckReport) -> Path | None:
    """Rewrite ``log/interval.csv`` with the recomputed quality columns and refresh the
    file's entry in ``manifest.json``. Returns the file written, or None without a log."""
    if report.quality is None:
        return None
    interval = data.log["interval"].copy()
    for column in report.quality.columns:
        interval[column] = report.quality[column].to_numpy()
    path = write_table("interval", interval, data.root)
    manifest_path = data.root / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entry = manifest.get("files", {}).get(tables.INTERVAL.file)
        if entry is not None:
            entry["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            manifest_path.write_text(
                json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
            )
    return path
