"""Bring a depth log from a site CSV into the form of the data contract
(``mwd-sim import-csv``), and the reverse for showing a log in field units.

A mapping (YAML) says which source column feeds which contract column and how to
convert it to the stored unit::

    read: {delimiter: ";"}
    fixed: {config_id: RIG7-A}            # the same value in every row
    columns:
      hole_id: Hole                       # short form: source column, no conversion
      rop_m_s: {source: "ROP [m/min]", scale: 0.0166667}
      p_feed_A: {source: "Feed [bar]", scale: 1.0e5}
      air_p: {source: "Air [bar g]", scale: 1.0e5, pressure: gauge}
    depth: {source: "Depth [m]", position: end, interval_m: 0.1}
    rig_config: {method: ROTARY, bit_d_nominal_m: 0.229}

A time log (``table: sample``) is brought in the same way: the columns are those of
the ``sample`` table, with a time column (``t_s`` or ``t_utc``) and ``md_m``. The
importer numbers the samples, follows the bottom of the hole, sets the quality bits
that time and depth decide, and makes the depth log with the aggregator of the logger
(eq. L1); see :func:`import_samples`.

A stored value is ``source * scale + offset``. ``pressure`` states whether the source
is a gauge or an absolute pressure; the importer adds or subtracts the atmospheric
pressure where the channel dictionary stores the other kind. Nothing is filled in: a
column that the mapping does not give stays blank.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    PositiveFloat,
    model_validator,
)

from mwd_sim import units
from mwd_sim.contract import check, tables
from mwd_sim.contract.writer import FLOAT_FORMAT, write_manifest, write_table
from mwd_sim.control.state_machine import NEW_DEPTH_STATES, STATES
from mwd_sim.interaction.energy import se_bin_pa
from mwd_sim.measurement import quality as q
from mwd_sim.measurement.channels import CHANNELS, MEASURED_ORDER, WORK_COLUMNS
from mwd_sim.measurement.logger import DepthAggregator, DepthTracker, IntervalRow

_PRESSURE_KIND = {"Pa_g": "gauge", "Pa_abs": "absolute"}
_NOT_MAPPABLE = {
    "interval": ("quality", *q.QFRAC_COLUMNS),
    # The importer makes these from the time and the depth of the samples.
    "sample": ("quality", "seq", "bottom_m", "rop_m_s"),
}
_SCHEMA = {"interval": tables.INTERVAL, "sample": tables.SAMPLE}
_HOLE_FIXED = ("config_id", "run_id")  # fixed fields of a time log outside ``sample``
_OUT_OF_HOLE = ("POSITION", "APPROACH", "END")
_REENTRY_TOL_M = 1.0e-6
_DEPTH_TOL_M = 1.0e-6
_RPM_PER_RAD_S = 60.0 / (2.0 * math.pi)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceColumn(_Model):
    source: str
    scale: float = 1.0
    offset: float = 0.0
    pressure: Literal["gauge", "absolute"] | None = None

    @model_validator(mode="after")
    def _check(self) -> SourceColumn:
        if self.scale == 0:
            raise ValueError("scale must not be zero")
        return self


class DepthColumn(_Model):
    """One depth column of the source and the constant interval that it stands for."""

    source: str
    scale: float = 1.0
    position: Literal["start", "centre", "end"] = "end"
    interval_m: PositiveFloat


class SampleOptions(_Model):
    """How a time log becomes a depth log (``table: sample``)."""

    depth_interval_m: PositiveFloat
    # A sample without advance still counts as drilling time for this long after the
    # last advance (docs/DATA_CONTRACT.md §3.7; the assumed default of the simulator).
    valid_hold_s: NonNegativeFloat = 1.0
    # Largest change of the depth between two samples that is not a jump. Without it
    # no depth jump is looked for.
    depth_step_limit_m: PositiveFloat | None = None
    # Words of the source for the states of the contract, e.g. {Drilling: DRILL}.
    states: dict[str, str] = {}

    @model_validator(mode="after")
    def _check(self) -> SampleOptions:
        unknown = sorted(set(self.states.values()) - set(STATES))
        if unknown:
            raise ValueError(f"states: {unknown} are not states of the contract {list(STATES)}")
        return self


class ReadOptions(_Model):
    delimiter: str = ","
    decimal: str = "."
    encoding: str = "utf-8"
    skip_rows: int = Field(default=0, ge=0)


class ImportMapping(_Model):
    name: str | None = None
    table: Literal["interval", "sample"] = "interval"
    read: ReadOptions = ReadOptions()
    atmosphere_pa: PositiveFloat = units.ATM_PA
    fixed: dict[str, str | int | float] = {}
    columns: dict[str, SourceColumn]
    depth: DepthColumn | None = None
    sample: SampleOptions | None = None
    rig_config: dict[str, str | int | float | bool | None]
    hole: dict[str, str | int | float | None] = {}

    @model_validator(mode="before")
    @classmethod
    def _short_form(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("columns"), dict):
            data = dict(data)
            data["columns"] = {
                name: {"source": spec} if isinstance(spec, str) else spec
                for name, spec in data["columns"].items()
            }
        return data

    @model_validator(mode="after")
    def _check(self) -> ImportMapping:
        both = sorted(set(self.fixed) & set(self.columns))
        if both:
            raise ValueError(f"{both} are given in both 'fixed' and 'columns'")
        schema = _SCHEMA[self.table]
        for section, names in (("fixed", self.fixed), ("columns", self.columns)):
            for name in names:
                if name in _NOT_MAPPABLE[self.table]:
                    made = "sets the quality columns" if self.table == "interval" else "makes it"
                    raise ValueError(f"{section}.{name}: the importer {made}")
                if self.table == "sample" and section == "fixed" and name in _HOLE_FIXED:
                    continue  # go to the hole table and to the depth log
                if schema.column(name) is None:
                    raise ValueError(f"{section}.{name}: not a column of the {self.table} table")
        given = set(self.fixed) | set(self.columns)
        if self.table == "sample":
            self._check_sample(given)
        else:
            self._check_interval(given)
        for name, spec in self.columns.items():
            if spec.pressure is not None and _stored_pressure(name) is None:
                raise ValueError(f"columns.{name}.pressure: '{name}' is not a pressure channel")
        for name in self.rig_config:
            if tables.RIG_CONFIG.column(name) is None or name == "config_id":
                raise ValueError(f"rig_config.{name}: not a settable column of rig_config")
        if self.rig_config.get("method") not in ("TH", "DTH", "ROTARY"):
            raise ValueError("rig_config.method must be TH, DTH or ROTARY")
        for name in self.hole:
            if tables.HOLE.column(name) is None or name in ("hole_id", "config_id"):
                raise ValueError(f"hole.{name}: not a settable column of hole")
        return self

    def _check_interval(self, given: set[str]) -> None:
        if self.sample is not None:
            raise ValueError("'sample' is for a time log: give table: sample")
        for name in ("hole_id", "config_id"):
            if name not in given:
                raise ValueError(f"'{name}' must be given in 'fixed' or 'columns'")
        depth_columns = {"from_md_m", "to_md_m"} & given
        if self.depth is None and depth_columns != {"from_md_m", "to_md_m"}:
            raise ValueError("give 'depth', or both columns.from_md_m and columns.to_md_m")
        if self.depth is not None and depth_columns:
            raise ValueError(f"'depth' and columns {sorted(depth_columns)} exclude each other")

    def _check_sample(self, given: set[str]) -> None:
        if self.depth is not None:
            raise ValueError("'depth' is for a depth log: a time log gives columns.md_m")
        if self.sample is None:
            raise ValueError("a time log needs 'sample' with depth_interval_m")
        if "hole_id" not in given:
            raise ValueError("'hole_id' must be given in 'fixed' or 'columns'")
        if "config_id" not in self.fixed:
            raise ValueError("'config_id' must be given in 'fixed': one configuration per file")
        if "md_m" not in self.columns:
            raise ValueError("columns.md_m: a time log needs the depth of each sample")
        if not {"t_s", "t_utc"} & set(self.columns):
            raise ValueError("columns.t_s or columns.t_utc: a time log needs a time column")
        for name in ("rig_config.depth_interval_m", "rig_config.log_mode"):
            if name.split(".")[1] in self.rig_config:
                raise ValueError(f"{name}: the importer sets it for a time log")


def load_mapping(path: str | Path) -> ImportMapping:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: the mapping must be a YAML mapping")
    return ImportMapping.model_validate(data)


def _stored_pressure(name: str) -> str | None:
    """``gauge`` or ``absolute`` for a pressure channel, None for any other column."""
    return _PRESSURE_KIND.get(CHANNELS[name].unit) if name in CHANNELS else None


def _atmosphere_shift(name: str, spec: SourceColumn, atmosphere_pa: float) -> float:
    """What to add to the scaled source value to get the stored kind of pressure."""
    stored = _stored_pressure(name)
    if spec.pressure is None or stored is None or spec.pressure == stored:
        return 0.0
    return atmosphere_pa if stored == "absolute" else -atmosphere_pa


def _dtype(name: str, table: str = "interval") -> str:
    column = _SCHEMA[table].column(name)
    return "str" if column is None else column.dtype  # config_id of a time log


# ------------------------------------------------------------------------ import


def _converted(source: pd.DataFrame, mapping: ImportMapping) -> pd.DataFrame:
    """Mapped columns of the source in stored units, and the fixed fields."""
    wanted = {f"columns.{name}": spec.source for name, spec in mapping.columns.items()}
    if mapping.depth is not None:
        wanted["depth"] = mapping.depth.source
    missing = {where: name for where, name in wanted.items() if name not in source.columns}
    if missing:
        listed = ", ".join(f"{where}: '{name}'" for where, name in missing.items())
        raise ValueError(
            f"source columns not found ({listed}); the file has {list(source.columns)}"
        )

    data: dict[str, Any] = {}
    for name, spec in mapping.columns.items():
        raw = source[spec.source]
        kind = _dtype(name, mapping.table)
        if kind == "str":
            data[name] = raw.astype(str).str.strip().where(raw.notna(), None)
        else:
            shift = _atmosphere_shift(name, spec, mapping.atmosphere_pa)
            values = pd.to_numeric(raw, errors="coerce") * spec.scale + spec.offset + shift
            data[name] = values.round() if kind == "int" else values
    frame = pd.DataFrame(data, index=source.index)
    for name, value in mapping.fixed.items():
        frame[name] = str(value) if _dtype(name, mapping.table) == "str" else value
    return frame


def import_frame(source: pd.DataFrame, mapping: ImportMapping) -> dict[str, pd.DataFrame]:
    """Measured tables from a source frame: ``interval``, ``hole`` and ``rig_config``,
    and ``sample`` for a time log.

    Rows keep the order of the source. Cells that are not numbers where a number is
    expected become blanks.
    """
    if mapping.table == "sample":
        return import_samples(source, mapping)
    interval = _converted(source, mapping)
    if mapping.depth is not None:
        depth = pd.to_numeric(source[mapping.depth.source], errors="coerce") * mapping.depth.scale
        before = {"start": 0.0, "centre": 0.5, "end": 1.0}[mapping.depth.position]
        step = mapping.depth.interval_m
        interval["from_md_m"] = (depth - before * step).round(9)
        interval["to_md_m"] = (depth + (1.0 - before) * step).round(9)
    if "pass_id" not in interval.columns:
        interval["pass_id"] = 1
    interval = interval.reset_index(drop=True)

    first = interval.drop_duplicates("hole_id")[["hole_id", "config_id"]].reset_index(drop=True)
    hole = first.assign(order=first.groupby("config_id", sort=False).cumcount())
    for name, value in mapping.hole.items():
        hole[name] = value

    span = (interval["to_md_m"] - interval["from_md_m"]).median()
    settings: dict[str, Any] = {
        "log_mode": "depth",
        "depth_interval_m": None if pd.isna(span) else float(span),
        "exports_state": "state_main" in interval.columns,
        "calib_wob": False,
        "calib_torque": False,
        **mapping.rig_config,
    }
    rig_config = pd.DataFrame(
        [{"config_id": config_id, **settings} for config_id in dict.fromkeys(hole["config_id"])]
    )

    log = {
        "rig_config": tables.conform("rig_config", rig_config),
        "hole": tables.conform("hole", hole),
        "interval": interval,
    }
    log["interval"] = tables.conform("interval", _with_quality(log))
    return log


# ---------------------------------------------------------------------- time log


def _number(source: dict[str, Any], name: str) -> float | None:
    value = source.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


class _Nominal:
    """Derived channels of the samples from the nominal dimensions that the mapping
    gives in ``rig_config`` (eqs. A1 to A4, H1, S4). A value stays blank unless every
    dimension that it needs is there. The table has no column for the feed loss, the
    wall drag or the idle torque: they are not taken off."""

    def __init__(self, mapping: ImportMapping) -> None:
        rig = mapping.rig_config
        feed = [
            _number(rig, name)
            for name in ("feed_area_A_m2", "feed_area_B_m2", "feed_ratio", "feed_eff")
        ]
        self.rod_mass = _number(rig, "rod_mass_kg_per_m")
        self.rod_length = _number(rig, "rod_length_m")
        theta_deg = _number(mapping.hole, "plan_theta_deg")
        complete = None not in feed and self.rod_mass is not None and theta_deg is not None
        self.calib_wob = complete and rig.get("calib_wob", True) is not False
        self.feed = feed
        self.gravity = units.G_M_S2 * math.cos(math.radians(theta_deg or 0.0))
        disp, ratio = _number(rig, "rot_disp_m3_per_rev"), _number(rig, "rot_ratio")
        self.calib_torque = (
            disp is not None and ratio is not None and rig.get("calib_torque", True) is not False
        )
        self.torque_per_pa = (disp or 0.0) * (ratio or 0.0) / (2.0 * math.pi)
        diameter = _number(rig, "bit_d_nominal_m")
        self.bit_area_m2 = None if diameter is None else math.pi * diameter**2 / 4.0
        self.impact = rig.get("method") == "TH"

    def wob_n(self, part: pd.DataFrame) -> np.ndarray:
        """``wob_N``: feed force of the cylinder plus the weight of the string along
        the hole (eqs. A1 to A4)."""
        if not self.calib_wob or not {"p_feed_A", "p_feed_B"} <= set(part.columns):
            return np.full(len(part), np.nan)
        area_a, area_b, ratio, eff = self.feed
        assert area_a is not None and area_b is not None and ratio is not None
        assert eff is not None and self.rod_mass is not None
        force = part["p_feed_A"].to_numpy(dtype=float) * area_a
        force = force - part["p_feed_B"].to_numpy(dtype=float) * area_b
        length = np.maximum(part["md_m"].to_numpy(dtype=float), 0.0)
        if self.rod_length is not None and "rod_count" in part.columns:
            rods = part["rod_count"].to_numpy(dtype=float)
            length = np.where(np.isfinite(rods), rods * self.rod_length, length)
        wob = ratio * eff * force + length * self.rod_mass * self.gravity
        return np.where(wob < 0.0, 0.0, wob)  # a NaN stays a NaN

    def torque_nm(self, part: pd.DataFrame) -> np.ndarray:
        """``torque_bit_Nm`` from the rotation pressures (eq. H1)."""
        if not self.calib_torque or not {"p_rot_in", "p_rot_out"} <= set(part.columns):
            return np.full(len(part), np.nan)
        delta = part["p_rot_in"].to_numpy(dtype=float) - part["p_rot_out"].to_numpy(dtype=float)
        return delta * self.torque_per_pa

    def specific_energy_mpa(self, works: dict[str, np.ndarray], volume: np.ndarray) -> np.ndarray:
        """Specific energy of each interval from its works (eq. S4)."""
        parts = [works["work_axial_J"], works["work_rot_J"]]
        if self.impact:
            parts.append(works["work_impact_J"])
        valid = np.all([part >= 0 for part in parts], axis=0)
        return units.pa_to_mpa(np.where(valid, se_bin_pa(sum(parts), volume), np.nan))


def _hole_log(
    part: pd.DataFrame,
    channels: list[str],
    options: SampleOptions,
    nominal: _Nominal,
    plan_length_m: float | None,
) -> tuple[dict[str, np.ndarray], DepthAggregator, float, bool]:
    """Follow the bottom of one hole through its samples and collect them into depth
    intervals by the rules of the logger (eq. L1, docs/DATA_CONTRACT.md §3.7).

    Returns the columns that the importer adds to the samples (``bottom_m``,
    ``rop_m_s``, ``quality``), the aggregator with the closed rows, the sample period
    and whether the clock went backwards.
    """
    n = len(part)
    t = part["t_s"].to_numpy(dtype=float)
    md = part["md_m"].to_numpy(dtype=float)
    steps = np.diff(t)
    forward = np.isfinite(steps) & (steps > 0.0)
    nominal_s = float(np.median(steps[forward])) if forward.any() else 0.0
    period = np.concatenate([[nominal_s], np.where(forward, steps, nominal_s)])
    with_state = "state" in part.columns
    state = part["state"].to_numpy(dtype=object) if with_state else np.full(n, None)
    # Without a state every sample may make new depth.
    may_drill = np.array([name is None or name in NEW_DEPTH_STATES for name in state])
    pass_id = part["pass_id"].fillna(1).to_numpy(dtype=int)

    limit = options.depth_step_limit_m
    # With a step limit the offset of a jump is gone again within a micrometre.
    tracker = DepthTracker(math.inf, 0.0) if limit is None else DepthTracker(limit, _DEPTH_TOL_M)
    bottom = np.zeros(n)
    corrected = np.zeros(n)
    depth_error = np.zeros(n, dtype=bool)
    for i in range(n):
        if md[i] == md[i]:  # a blank depth moves nothing
            depth_error[i] = tracker.update(float(md[i]), bool(may_drill[i]))
        elif i:
            depth_error[i] = depth_error[i - 1]
        bottom[i] = tracker.bottom_m
        corrected[i] = tracker.corrected_md_m

    interval_m = options.depth_interval_m
    length = plan_length_m
    if length is None:  # the depth log ends with the interval that holds the bottom
        length = max(1, math.ceil(bottom[-1] / interval_m - 1e-9)) * interval_m
    capped = np.minimum(bottom, length)

    bit = q.QualityBit
    non_drilling, reentry_bit = int(bit.NON_DRILLING), int(bit.REENTRY)
    tracked = (int(bit.DEPTH_ERROR), reentry_bit, int(bit.CONTROL_INTERVENTION))
    aggregator = DepthAggregator(
        interval_m,
        length,
        n_channels=len(channels) + 2,
        n_work=len(WORK_COLUMNS),
        n_states=len(STATES) if with_state else 1,
        bits=tracked,
        n_counted=len(channels),
    )
    wob, torque = nominal.wob_n(part), nominal.torque_nm(part)
    omega = (
        part["rpm"].to_numpy(dtype=float) / _RPM_PER_RAD_S
        if "rpm" in part.columns
        else np.full(n, np.nan)
    )
    values = np.column_stack(
        [*(part[name].to_numpy(dtype=float) for name in channels), wob, torque]
    )
    rods = (
        part["rod_count"].fillna(0).to_numpy(dtype=int)
        if "rod_count" in part.columns
        else np.zeros(n, dtype=int)
    )
    state_index = {name: i for i, name in enumerate(STATES)}
    quality = np.zeros(n, dtype=np.int64)
    rop = np.full(n, np.nan)
    before = md_last = pass_bottom = 0.0
    last_advance_s = -math.inf
    current_pass = int(pass_id[0]) if n else 1
    for i in range(n):
        name = state[i]
        if pass_id[i] != current_pass:
            current_pass = int(pass_id[i])
            pass_bottom = float(bottom[i - 1])
            md_last = 0.0
        end = float(capped[i])
        new_m = end - before
        if new_m > 0.0:
            last_advance_s = t[i]
        drilling = bool(may_drill[i]) and t[i] - last_advance_s <= options.valid_hold_s + 1e-9
        bits = 0 if drilling else non_drilling
        if depth_error[i]:
            bits |= int(bit.DEPTH_ERROR)
        if name in ("LIMIT", "ANTI_JAM"):
            bits |= int(bit.CONTROL_INTERVENTION)
        if name == "REENTRY" or (current_pass > 1 and bottom[i] <= pass_bottom):
            # Inside the depth of the last pass: until this pass makes new depth.
            bits |= reentry_bit
        quality[i] = bits
        step_s = float(period[i])
        if step_s > 0.0:
            rop[i] = new_m / step_s
        works = (wob[i] * new_m, torque[i] * omega[i] * step_s, math.nan)
        index = state_index[name] if with_state and name is not None else 0
        if name == "REENTRY":
            # Through the depth that the last pass drilled: the sample lies where the
            # bit is, and none of it is new depth.
            stop = min(max(float(corrected[i]), 0.0), max(end - _REENTRY_TOL_M, 0.0))
            start = min(md_last, stop)
            md_last = stop
            aggregator.add(
                current_pass, step_s, start, stop, False, values[i], works,
                bits & ~non_drilling, index, int(rods[i]),
            )  # fmt: skip
        elif new_m > 0.0 or (name not in _OUT_OF_HOLE if with_state else end > 0.0):
            aggregator.add(
                current_pass, step_s, before, end, drilling, values[i], works,
                bits & ~non_drilling, index, int(rods[i]),
            )  # fmt: skip
        before = end
    aggregator.close()
    added = {"bottom_m": bottom, "rop_m_s": rop, "quality": quality}
    return added, aggregator, nominal_s, bool((steps[np.isfinite(steps)] < 0.0).any())


def _interval_rows(
    rows: list[IntervalRow],
    aggregator: DepthAggregator,
    channels: list[str],
    nominal: _Nominal,
    with_state: bool,
    with_rods: bool,
) -> pd.DataFrame:
    """Depth log of one hole from the closed rows of the aggregator."""
    n_ch = len(channels)
    bounds = [aggregator.bounds(row.index) for row in rows]
    new_length = np.array([row.new_length_m for row in rows])
    t_valid = np.array([row.t_valid_s for row in rows])
    with np.errstate(divide="ignore", invalid="ignore"):
        rate = np.where(t_valid > 0, new_length / t_valid, 0.0)
    works = {name: np.array([row.work(j) for row in rows]) for j, name in enumerate(WORK_COLUMNS)}
    area = nominal.bit_area_m2
    volume = np.full(len(rows), np.nan) if area is None else area * new_length
    n_samples = np.array([row.n_samples for row in rows], dtype=int)
    # The depth of a sample counts as a value of its own, as in the simulator.
    n_values = np.array([row.n_values for row in rows], dtype=float) + n_samples
    n_missing = np.array([row.n_missing for row in rows], dtype=float)
    bit = q.QualityBit
    data: dict[str, Any] = {
        "pass_id": [row.pass_id for row in rows],
        "from_md_m": [low for low, _ in bounds],
        "to_md_m": [high for _, high in bounds],
        "t_valid_s": t_valid,
        "t_total_s": [row.t_total_s for row in rows],
        "new_length_m": new_length,
        **{name: [row.channel_mean(i) for row in rows] for i, name in enumerate(channels)},
        "rop_m_s": rate,
        "wob_N": [row.channel_mean(n_ch) for row in rows],
        "torque_bit_Nm": [row.channel_mean(n_ch + 1) for row in rows],
        **works,
        "work_lost_J": [row.work_lost_j for row in rows],
        "volume_new_m3": volume,
        "se_MPa": nominal.specific_energy_mpa(works, volume),
        "n_samples": n_samples,
        "missing_frac": np.divide(n_missing, n_values, out=np.zeros(len(rows)), where=n_values > 0),
        **{
            q.qfrac_column(value): [row.bit_fraction(int(value)) for row in rows]
            for value in (bit.DEPTH_ERROR, bit.REENTRY, bit.CONTROL_INTERVENTION)
        },
    }
    if with_rods:
        data["rod_count"] = [row.rod_count for row in rows]
    if with_state:
        data["state_main"] = [STATES[row.state_main()] for row in rows]
    return pd.DataFrame(data)


def import_samples(source: pd.DataFrame, mapping: ImportMapping) -> dict[str, pd.DataFrame]:
    """Measured tables from a time log: ``sample``, the depth log ``interval`` made
    from it, ``hole`` and ``rig_config``.

    Hole by hole in row order: ``seq`` numbers the samples; ``bottom_m`` follows the
    deepest depth (in the states that make new depth if a state column is mapped, in
    every sample otherwise); the penetration rate of a sample is its advance over the
    time since the sample before. The depth log comes from the aggregator of the
    logger (eq. L1) with the rule for drilling time of docs/DATA_CONTRACT.md §3.7.
    Derived channels need the nominal dimensions of the mechanism in ``rig_config``;
    without them they stay blank.
    """
    options = mapping.sample
    assert options is not None
    frame = _converted(source, mapping).reset_index(drop=True)
    if "t_s" not in frame.columns:
        stamps = pd.to_datetime(frame["t_utc"], errors="coerce", utc=True)
        frame["t_s"] = (stamps - stamps.min()).dt.total_seconds()
    with_state = "state" in frame.columns
    if with_state:
        frame["state"] = frame["state"].map(lambda v: options.states.get(v, v), na_action="ignore")
        unknown = sorted(set(frame["state"].dropna()) - set(STATES))
        if unknown:
            raise ValueError(
                f"columns.state: {unknown[:8]} are not states of the contract; "
                f"name them in sample.states (states: {', '.join(STATES)})"
            )
    if "pass_id" not in frame.columns:
        frame["pass_id"] = 1
    config_id = str(mapping.fixed["config_id"])
    run_id = mapping.fixed.get("run_id")
    channels = [name for name in MEASURED_ORDER if name in frame.columns and name != "rop_m_s"]
    nominal = _Nominal(mapping)
    plan_length = _number(mapping.hole, "plan_length_m")

    added = {
        "bottom_m": np.zeros(len(frame)),
        "rop_m_s": np.zeros(len(frame)),
        "quality": np.zeros(len(frame), dtype=np.int64),
    }
    intervals, hole_rows, periods, reset_holes = [], [], [], set()
    for hole_id, part in frame.groupby("hole_id", sort=False):
        columns, aggregator, period_s, clock_reset = _hole_log(
            part, channels, options, nominal, plan_length
        )
        for name, values in columns.items():
            added[name][part.index.to_numpy()] = values
        rows = _interval_rows(
            aggregator.rows, aggregator, channels, nominal, with_state, "rod_count" in frame.columns
        )
        rows.insert(0, "hole_id", hole_id)
        intervals.append(rows)
        t = part["t_s"]
        hole_rows.append(
            {"hole_id": hole_id, "config_id": config_id, "t_start_s": t.min(), "t_end_s": t.max()}
        )
        if period_s > 0:
            periods.append(period_s)
        if clock_reset:
            reset_holes.add(hole_id)

    sample = frame.drop(columns=[name for name in _HOLE_FIXED if name in frame.columns])
    sample["seq"] = np.arange(1, len(sample) + 1)
    for name, values in added.items():
        sample[name] = values

    hole = pd.DataFrame(hole_rows, columns=["hole_id", "config_id", "t_start_s", "t_end_s"])
    hole["order"] = np.arange(len(hole))
    for name, value in mapping.hole.items():
        hole[name] = value

    settings: dict[str, Any] = {
        **mapping.rig_config,
        "log_mode": "time+depth",
        "time_rate_hz": round(1.0 / float(np.median(periods)), 6) if periods else None,
        "depth_interval_m": options.depth_interval_m,
        "exports_state": with_state,
        "calib_wob": nominal.calib_wob,
        "calib_torque": nominal.calib_torque,
    }
    rig_config = pd.DataFrame([{"config_id": config_id, **settings}])

    interval = pd.concat(intervals, ignore_index=True) if intervals else pd.DataFrame()
    interval["config_id"] = config_id
    interval["run_id"] = None if run_id is None else str(run_id)
    interval = tables.conform("interval", interval)
    bit = q.QualityBit
    n = len(interval)
    fractions = {
        int(bit.TIME_ERROR): interval["hole_id"].isin(reset_holes).to_numpy().astype(float),
        int(bit.NON_DRILLING): q.non_drilling_fraction(interval),
        int(bit.TOOL_UNKNOWN): interval["run_id"].isna().to_numpy().astype(float),
        int(bit.CALIBRATION_MISSING): np.full(
            n, float(not (nominal.calib_wob and nominal.calib_torque))
        ),
        int(bit.LONG_GAP): q.long_gap(interval, channels).astype(float),
        # No coordinates and no survey come with a time log.
        int(bit.POSITION_UNCERTAIN): q.position_uncertain(interval, set()).astype(float),
    }
    for value in q.LOGGER_BITS:
        column = q.qfrac_column(value)
        if value in fractions:
            interval[column] = fractions[value]
        elif column in interval.columns:
            fractions[value] = interval[column].to_numpy(dtype=float)
        else:
            interval[column] = 0.0
    interval["quality"] = q.combine(fractions, n)
    return {
        "rig_config": tables.conform("rig_config", rig_config),
        "hole": tables.conform("hole", hole),
        "sample": tables.conform("sample", sample),
        "interval": tables.conform("interval", interval),
    }


def _with_quality(log: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Depth log with the quality columns that the measured data decide, plus the bits
    that follow from what the import does not know: no bit run (64), no calibration (128)."""
    interval = log["interval"].copy()
    interval["quality"] = 0
    fractions, decided = check.quality_fractions(log, ranges={})
    bit = q.QualityBit
    all_rows = np.ones(len(interval), dtype=bool)
    no_run = (
        interval["run_id"].isna().to_numpy() if "run_id" in interval.columns else all_rows.copy()
    )
    calibrated = log["rig_config"].set_index("config_id")[["calib_wob", "calib_torque"]].all(axis=1)
    no_calibration = ~interval["config_id"].map(calibrated).fillna(False).to_numpy(dtype=bool)
    fractions[int(bit.TOOL_UNKNOWN)] = no_run.astype(float)
    fractions[int(bit.CALIBRATION_MISSING)] = no_calibration.astype(float)
    decided[int(bit.TOOL_UNKNOWN)] = decided[int(bit.CALIBRATION_MISSING)] = all_rows
    quality = check.merged_quality(interval, fractions, decided)
    for column in quality.columns:
        interval[column] = quality[column].to_numpy()
    return interval


def read_source(path: str | Path, mapping: ImportMapping) -> pd.DataFrame:
    options = mapping.read
    return pd.read_csv(
        path,
        sep=options.delimiter,
        decimal=options.decimal,
        encoding=options.encoding,
        skiprows=options.skip_rows,
    )


def import_csv(
    source_path: str | Path,
    mapping: ImportMapping,
    out_dir: str | Path,
    name: str | None = None,
) -> dict[str, Path]:
    """Import a site CSV and write ``log/`` and ``manifest.json`` below ``out_dir``.
    The run is named ``name``, or after the mapping, or after the file."""
    source_path, out = Path(source_path), Path(out_dir)
    log = import_frame(read_source(source_path, mapping), mapping)
    out.mkdir(parents=True, exist_ok=True)
    paths = {name: write_table(name, frame, out) for name, frame in log.items()}
    paths["manifest"] = write_manifest(
        out,
        paths,
        {name: len(frame) for name, frame in log.items()},
        {
            "scenario": name or mapping.name or source_path.stem,
            "kind": "imported",
            "imported_from": {
                "table": mapping.table,
                "file": source_path.name,
                "sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
            },
        },
    )
    return paths


# ------------------------------------------------------------------------ export


def to_source_frame(frame: pd.DataFrame, mapping: ImportMapping) -> pd.DataFrame:
    """A depth log, or the samples of a time log, in the columns and units of the
    source: the inverse of the mapping.

    Fixed fields have no source column and are left out.
    """
    out: dict[str, Any] = {}
    depth = mapping.depth
    if depth is not None:
        before = {"start": 0.0, "centre": 0.5, "end": 1.0}[depth.position]
        position = frame["from_md_m"] + before * (frame["to_md_m"] - frame["from_md_m"])
        out[depth.source] = (position / depth.scale).round(9)
    for name, spec in mapping.columns.items():
        if name not in frame.columns:
            kind = "depth log" if mapping.table == "interval" else "time log"
            raise ValueError(f"columns.{name}: the {kind} has no column '{name}'")
        if _dtype(name, mapping.table) == "str":
            out[spec.source] = frame[name]
            continue
        shift = _atmosphere_shift(name, spec, mapping.atmosphere_pa)
        out[spec.source] = (frame[name] - shift - spec.offset) / spec.scale
    ordered = list(dict.fromkeys(s.source for s in mapping.columns.values()))
    if depth is not None:
        ordered.insert(min(1, len(ordered)), depth.source)
        ordered = list(dict.fromkeys(ordered))
    return pd.DataFrame(out)[ordered]


def write_source_csv(frame: pd.DataFrame, mapping: ImportMapping, path: str | Path) -> Path:
    """Write a depth log or a time log as a site CSV with the read options of the mapping."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    to_source_frame(frame, mapping).to_csv(
        path,
        index=False,
        sep=mapping.read.delimiter,
        decimal=mapping.read.decimal,
        float_format=FLOAT_FORMAT,
        lineterminator="\n",
        encoding=mapping.read.encoding,
    )
    return path
