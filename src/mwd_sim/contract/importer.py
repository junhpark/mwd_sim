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

A stored value is ``source * scale + offset``. ``pressure`` states whether the source
is a gauge or an absolute pressure; the importer adds or subtracts the atmospheric
pressure where the channel dictionary stores the other kind. Nothing is filled in: a
column that the mapping does not give stays blank.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, model_validator

from mwd_sim import units
from mwd_sim.contract import check, tables
from mwd_sim.contract.writer import FLOAT_FORMAT, write_manifest, write_table
from mwd_sim.measurement import quality as q
from mwd_sim.measurement.channels import CHANNELS

_PRESSURE_KIND = {"Pa_g": "gauge", "Pa_abs": "absolute"}
_NOT_MAPPABLE = ("quality", *q.QFRAC_COLUMNS)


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


class ReadOptions(_Model):
    delimiter: str = ","
    decimal: str = "."
    encoding: str = "utf-8"
    skip_rows: int = Field(default=0, ge=0)


class ImportMapping(_Model):
    name: str | None = None
    read: ReadOptions = ReadOptions()
    atmosphere_pa: PositiveFloat = units.ATM_PA
    fixed: dict[str, str | int | float] = {}
    columns: dict[str, SourceColumn]
    depth: DepthColumn | None = None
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
        for section, names in (("fixed", self.fixed), ("columns", self.columns)):
            for name in names:
                if name in _NOT_MAPPABLE:
                    raise ValueError(f"{section}.{name}: the importer sets the quality columns")
                if tables.INTERVAL.column(name) is None:
                    raise ValueError(f"{section}.{name}: not a column of the interval table")
        given = set(self.fixed) | set(self.columns)
        for name in ("hole_id", "config_id"):
            if name not in given:
                raise ValueError(f"'{name}' must be given in 'fixed' or 'columns'")
        depth_columns = {"from_md_m", "to_md_m"} & given
        if self.depth is None and depth_columns != {"from_md_m", "to_md_m"}:
            raise ValueError("give 'depth', or both columns.from_md_m and columns.to_md_m")
        if self.depth is not None and depth_columns:
            raise ValueError(f"'depth' and columns {sorted(depth_columns)} exclude each other")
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


def _dtype(name: str) -> str:
    column = tables.INTERVAL.column(name)
    assert column is not None
    return column.dtype


# ------------------------------------------------------------------------ import


def import_frame(source: pd.DataFrame, mapping: ImportMapping) -> dict[str, pd.DataFrame]:
    """Measured tables (``interval``, ``hole``, ``rig_config``) from a source frame.

    Rows keep the order of the source. Cells that are not numbers where a number is
    expected become blanks.
    """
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
        kind = _dtype(name)
        if kind == "str":
            data[name] = raw.astype(str).str.strip().where(raw.notna(), None)
        else:
            shift = _atmosphere_shift(name, spec, mapping.atmosphere_pa)
            values = pd.to_numeric(raw, errors="coerce") * spec.scale + spec.offset + shift
            data[name] = values.round() if kind == "int" else values
    interval = pd.DataFrame(data, index=source.index)
    for name, value in mapping.fixed.items():
        interval[name] = str(value) if _dtype(name) == "str" else value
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
    source_path: str | Path, mapping: ImportMapping, out_dir: str | Path
) -> dict[str, Path]:
    """Import a site CSV and write ``log/`` and ``manifest.json`` below ``out_dir``."""
    source_path, out = Path(source_path), Path(out_dir)
    log = import_frame(read_source(source_path, mapping), mapping)
    out.mkdir(parents=True, exist_ok=True)
    paths = {name: write_table(name, frame, out) for name, frame in log.items()}
    paths["manifest"] = write_manifest(
        out,
        paths,
        {name: len(frame) for name, frame in log.items()},
        {
            "scenario": mapping.name or source_path.stem,
            "kind": "imported",
            "imported_from": {
                "file": source_path.name,
                "sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
            },
        },
    )
    return paths


# ------------------------------------------------------------------------ export


def to_source_frame(interval: pd.DataFrame, mapping: ImportMapping) -> pd.DataFrame:
    """Depth log in the columns and units of the source: the inverse of the mapping.

    Fixed fields have no source column and are left out.
    """
    out: dict[str, Any] = {}
    depth = mapping.depth
    if depth is not None:
        before = {"start": 0.0, "centre": 0.5, "end": 1.0}[depth.position]
        position = interval["from_md_m"] + before * (interval["to_md_m"] - interval["from_md_m"])
        out[depth.source] = (position / depth.scale).round(9)
    for name, spec in mapping.columns.items():
        if name not in interval.columns:
            raise ValueError(f"columns.{name}: the depth log has no column '{name}'")
        if _dtype(name) == "str":
            out[spec.source] = interval[name]
            continue
        shift = _atmosphere_shift(name, spec, mapping.atmosphere_pa)
        out[spec.source] = (interval[name] - shift - spec.offset) / spec.scale
    ordered = list(dict.fromkeys(s.source for s in mapping.columns.values()))
    if depth is not None:
        ordered.insert(min(1, len(ordered)), depth.source)
        ordered = list(dict.fromkeys(ordered))
    return pd.DataFrame(out)[ordered]


def write_source_csv(interval: pd.DataFrame, mapping: ImportMapping, path: str | Path) -> Path:
    """Write a depth log as a site CSV with the read options of the mapping."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    to_source_frame(interval, mapping).to_csv(
        path,
        index=False,
        sep=mapping.read.delimiter,
        decimal=mapping.read.decimal,
        float_format=FLOAT_FORMAT,
        lineterminator="\n",
        encoding=mapping.read.encoding,
    )
    return path
