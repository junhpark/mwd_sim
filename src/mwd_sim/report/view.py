"""Tables of the data contract as the UI takes them (docs/PHASE4.md, designs 3 and 4):
column-wise arrays in stored units, the table of display units, the detail of one
depth interval and the hole paths of the 3D view.

Nothing is computed here beyond selecting rows and naming what a value is. Truth
columns are added only where the caller asks for them, and only if the run has them.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from mwd_sim import __version__
from mwd_sim.contract import CONTRACT_VERSION, tables
from mwd_sim.contract.reader import RunData
from mwd_sim.contract.tables import EVENT_TYPES
from mwd_sim.conventions import tangent
from mwd_sim.data import load_table
from mwd_sim.measurement import quality as q
from mwd_sim.measurement.channels import CHANNELS, DERIVED_CHANNELS, WORK_COLUMNS, field_unit
from mwd_sim.report.tracks import track_table

MAX_SAMPLE_ROWS = 200_000
# Units of columns that are not in the channel dictionary, for the display table.
_EXTRA_UNITS: dict[str, str] = {
    "rop_true_m_s": "m/s",
    "wob_true_N": "N",
    "torque_bit_true_Nm": "Nm",
    "torque_head_true_Nm": "Nm",
    "feed_cmd": "Pa_g",
    "dp_hammer_Pa": "Pa_g",
    "u_return_m_s": "m/s",
}
# Why a derived channel has no value without a calibration (docs/DATA_CONTRACT.md §5).
_CALIBRATION = {
    "wob_N": ("calib_wob",),
    "torque_bit_Nm": ("calib_torque",),
    "se_MPa": ("calib_wob", "calib_torque"),
}
_NEEDS_NEW_DEPTH = ("rop_m_s", "se_MPa")
# A value that is computed from one sensor has no value where that sensor is missing.
_NEEDS_CHANNEL = {"work_impact_J": "p_perc"}


class NotFound(LookupError):
    """A hole, interval or table that the run does not have."""


# ------------------------------------------------------------------- JSON values


def six(value: Any) -> float | None:
    """A float with six significant digits, or None for a blank."""
    if value is None or pd.isna(value):
        return None
    value = float(value)
    return float(f"{value:.6g}") if np.isfinite(value) else None


def json_list(values: Any, rounded: bool = False) -> list[Any]:
    """A column as a JSON list: blanks are None, never NaN.

    Tables read from a run directory hold six significant digits already; ``rounded``
    cuts values that were computed here or come straight from the engine.
    """
    series = values if isinstance(values, pd.Series) else pd.Series(values)
    if pd.api.types.is_bool_dtype(series) and not series.isna().any():
        return series.astype(bool).tolist()
    if pd.api.types.is_integer_dtype(series):
        blank = series.isna().to_numpy()
        if not blank.any():
            return series.astype("int64").tolist()
        out = series.to_numpy(dtype=object, copy=True)
        out[blank] = None
        return [None if v is None else int(v) for v in out]
    if pd.api.types.is_float_dtype(series):
        array = series.to_numpy(dtype=float)
        if rounded:
            array = np.array(np.char.mod("%.6g", array), dtype=float)
        ok = np.isfinite(array)
        if ok.all():
            return array.tolist()
        out = array.astype(object)
        out[~ok] = None
        return out.tolist()
    out = series.to_numpy(dtype=object, copy=True)
    blank = pd.isna(series).to_numpy()
    out[blank] = None
    return [v.item() if isinstance(v, np.generic) else v for v in out]


def columns_json(
    frame: pd.DataFrame, columns: list[str] | None = None, rounded: bool = False
) -> dict[str, list[Any]]:
    """A frame as ``{column: [values]}`` in the column order of the frame."""
    names = [c for c in frame.columns if columns is None or c in columns]
    return {name: json_list(frame[name], rounded) for name in names}


# -------------------------------------------------------------------------- meta


def display_units(names: list[str] | None = None) -> dict[str, dict[str, Any]]:
    """Stored unit, display unit and the coefficients of ``shown = stored * factor +
    offset`` for every channel (``measurement.channels.field_unit``)."""
    out: dict[str, dict[str, Any]] = {}
    for name in names or [*CHANNELS, *_EXTRA_UNITS]:
        if name in CHANNELS:
            stored = CHANNELS[name].unit
            unit, factor, offset = field_unit(name)
        else:
            stored = _EXTRA_UNITS.get(name, "")
            unit, factor, offset = _unit_of(stored)
        out[name] = {"stored": stored, "unit": unit, "factor": factor, "offset": offset}
    return out


def _unit_of(stored: str) -> tuple[str, float, float]:
    from mwd_sim.measurement.channels import FIELD_UNITS

    return FIELD_UNITS.get(stored, (stored, 1.0, 0.0))


def meta() -> dict[str, Any]:
    """What the UI needs to read the tables: the channel dictionary with display
    units, quality bits, operating states, event types, tracks and colours."""
    shown = display_units()
    channels = [
        {
            "name": row["field"],
            "unit": row["unit_or_type"],
            "kind": row["origin"],
            "meaning": row["meaning_ko"],
            "display_unit": shown[row["field"]]["unit"],
            "factor": shown[row["field"]]["factor"],
            "offset": shown[row["field"]]["offset"],
        }
        for row in load_table("channels")
    ]
    channels += [
        {
            "name": name,
            "unit": info["stored"],
            "kind": "command" if name.endswith("_cmd") else "truth",
            "meaning": "",
            "display_unit": info["unit"],
            "factor": info["factor"],
            "offset": info["offset"],
        }
        for name, info in display_units(list(_EXTRA_UNITS)).items()
        if name not in CHANNELS
    ]
    return {
        "package": "mwd-sim",
        "version": __version__,
        "contract_version": CONTRACT_VERSION,
        "channels": channels,
        "quality_bits": [
            {
                "bit": int(row["bit"]),
                "name": row["name"],
                "meaning": row["meaning_ko"],
                "set_by": row["set_by"],
            }
            for row in load_table("quality_bits")
        ],
        "states": [
            {
                "name": row["state"],
                "meaning": row["meaning_ko"],
                "new_depth": row["new_depth"] == "yes",
            }
            for row in load_table("states")
        ],
        "event_types": list(EVENT_TYPES),
        "truth_event_types": list(tables.EVENT_TRUTH_TYPES),
        "tracks": track_table(),
    }


# ------------------------------------------------------------------------- holes


def _hole_rows(frame: pd.DataFrame | None, hole_id: str) -> pd.DataFrame | None:
    if frame is None or "hole_id" not in frame.columns:
        return None
    return frame[frame["hole_id"] == hole_id].reset_index(drop=True)


def _check_hole(run: RunData, hole_id: str) -> None:
    interval = run.log.get("interval")
    hole = run.log.get("hole")
    known = set(hole["hole_id"]) if hole is not None else set()
    if interval is not None:
        known |= set(interval["hole_id"])
    if hole_id not in known:
        raise NotFound(f"hole '{hole_id}' is not in run '{run.name}'")


def hole_interval(run: RunData, hole_id: str, truth: bool = False) -> dict[str, Any]:
    """The depth log of one hole. With ``truth`` the truth columns of the same
    intervals come along under ``truth``; the rows line up one to one."""
    _check_hole(run, hole_id)
    rows = _hole_rows(run.log["interval"], hole_id)
    assert rows is not None
    out: dict[str, Any] = {"hole_id": hole_id, "rows": len(rows), "columns": columns_json(rows)}
    if truth:
        true_rows = _hole_rows(run.truth.get("interval_truth"), hole_id)
        out["has_truth"] = true_rows is not None
        if true_rows is not None:
            key = ["pass_id", "from_md_m", "to_md_m"]
            aligned = rows[key].merge(true_rows, on=key, how="left", validate="one_to_one")
            out["truth"] = columns_json(aligned.drop(columns=[*key, "hole_id"]))
    return out


def hole_sample(
    run: RunData,
    hole_id: str,
    columns: list[str] | None = None,
    truth: bool = False,
    max_rows: int = MAX_SAMPLE_ROWS,
) -> dict[str, Any]:
    """The time log of one hole, all of it. Above ``max_rows`` every n-th row is sent
    and ``decimated`` says so. ``columns`` picks channels; the keys always come."""
    _check_hole(run, hole_id)
    rows = _hole_rows(run.log.get("sample"), hole_id)
    if rows is None:
        raise NotFound(f"run '{run.name}' has no time log")
    step = max(1, -(-len(rows) // max_rows))
    picked = rows.iloc[::step] if step > 1 else rows
    names = None if columns is None else ["pass_id", "t_s", "seq", *columns]
    out: dict[str, Any] = {
        "hole_id": hole_id,
        "rows": len(picked),
        "total_rows": len(rows),
        "decimated": step > 1,
        "columns": columns_json(picked.drop(columns="hole_id"), names),
    }
    if truth:
        true_rows = _hole_rows(run.truth.get("sample_truth"), hole_id)
        out["has_truth"] = true_rows is not None
        if true_rows is not None:
            # Same engine, same rows: the tables share their keys in order.
            true_rows = true_rows.iloc[::step] if step > 1 else true_rows
            keys = ["hole_id", "pass_id", "t_s", "seq"]
            out["truth"] = columns_json(true_rows.drop(columns=keys), columns)
    return out


def hole_events(run: RunData, hole_id: str, truth: bool = False) -> dict[str, Any]:
    """The events of one hole; with ``truth`` the truth events as well."""
    _check_hole(run, hole_id)
    rows = _hole_rows(run.log.get("event"), hole_id)
    out: dict[str, Any] = {
        "hole_id": hole_id,
        "columns": columns_json(rows.drop(columns="hole_id")) if rows is not None else {},
    }
    if truth:
        true_rows = _hole_rows(run.truth.get("event_truth"), hole_id)
        out["has_truth"] = true_rows is not None
        if true_rows is not None:
            out["truth"] = columns_json(true_rows.drop(columns="hole_id"))
    return out


def hole_prediction(run: RunData, hole_id: str) -> dict[str, Any]:
    """Rows of the ``prediction`` table of one hole, as an outside tool wrote them."""
    _check_hole(run, hole_id)
    rows = _hole_rows(run.prediction, hole_id)
    if rows is None:
        return {"hole_id": hole_id, "rows": 0, "columns": {}}
    return {
        "hole_id": hole_id,
        "rows": len(rows),
        "columns": columns_json(rows.drop(columns="hole_id")),
    }


# ---------------------------------------------------------------- interval detail


def _record(frame: pd.DataFrame | None, column: str, value: Any) -> dict[str, Any] | None:
    if frame is None or column not in frame.columns or value is None:
        return None
    rows = frame[frame[column] == value]
    if not len(rows):
        return None
    return {name: json_list(rows[name].iloc[:1])[0] for name in rows.columns}


def _blank_reason(
    name: str,
    row: pd.Series,
    config: dict[str, Any] | None,
    channel_doc: dict[str, Any],
    saturated: bool,
) -> str:
    """Why a value is blank: ``not_installed``, ``no_calibration``, ``no_new_depth``,
    ``saturated`` or ``missing`` (docs/DATA_CONTRACT.md §5)."""
    needs = _NEEDS_CHANNEL.get(name, name)
    if needs in channel_doc and not channel_doc[needs].get("installed", True):
        return "not_installed"
    if name in _CALIBRATION and config is not None:
        if not all(bool(config.get(flag)) for flag in _CALIBRATION[name]):
            return "no_calibration"
    new = row.get("new_length_m")
    if name in _NEEDS_NEW_DEPTH and new is not None and not pd.isna(new) and float(new) <= 0.0:
        return "no_new_depth"
    return "saturated" if saturated else "missing"


def interval_detail(run: RunData, hole_id: str, index: int, truth: bool = False) -> dict[str, Any]:
    """One depth interval of a hole: every value with its kind (sensor, derived, ...),
    the configuration and the bit run that apply, the quality bits by name and, for a
    blank, the reason."""
    _check_hole(run, hole_id)
    rows = _hole_rows(run.log["interval"], hole_id)
    assert rows is not None
    if not 0 <= index < len(rows):
        raise NotFound(f"hole '{hole_id}' has no interval {index} (it has {len(rows)})")
    row = rows.iloc[index]
    config_id = row.get("config_id")
    config = _record(run.log.get("rig_config"), "config_id", config_id)
    document = run.rig_documents.get(str(config_id), {}) if config_id is not None else {}
    channel_doc: dict[str, Any] = document.get("channels", {}) or {}
    run_id = None if pd.isna(row.get("run_id")) else row.get("run_id")
    quality = 0 if pd.isna(row.get("quality")) else int(row.get("quality"))
    saturated = bool(quality & int(q.QualityBit.SATURATED))

    names = [n for n in rows.columns if n in CHANNELS and CHANNELS[n].origin != "key"]
    names = [n for n in names if n not in ("quality", "md_m")]
    names += [n for n in WORK_COLUMNS if n in rows.columns]
    # Channels that the configuration knows but did not record have no column.
    absent = [
        n
        for n in channel_doc
        if n not in rows.columns and n in CHANNELS and tables.INTERVAL.column(n) is not None
    ]
    absent += [n for n in DERIVED_CHANNELS if n not in rows.columns and n not in absent]
    values = []
    for name in [*names, *absent]:
        value = six(row[name]) if name in rows.columns else None
        kind = CHANNELS[name].origin if name in CHANNELS else "derived"
        unit = CHANNELS[name].unit if name in CHANNELS else "J"
        if value is not None and unit == "int":
            value = int(value)
        entry: dict[str, Any] = {"name": name, "kind": kind, "unit": unit, "value": value}
        if value is None:
            entry["blank_reason"] = (
                "not_installed"
                if name in absent and name not in _CALIBRATION
                else _blank_reason(name, row, config, channel_doc, saturated)
            )
        elif saturated and name in channel_doc:
            low, high = channel_doc[name].get("range", (None, None))
            at_limit = (high is not None and value >= high) or (low is not None and value <= low)
            if at_limit:
                entry["saturated"] = True
        values.append(entry)

    bits = []
    for bit, name in q.BIT_NAMES.items():
        if quality & bit:
            fraction = row.get(q.qfrac_column(bit)) if bit in q.LOGGER_BITS else None
            bits.append({"bit": bit, "name": name, "fraction": six(fraction)})
    out: dict[str, Any] = {
        "hole_id": hole_id,
        "index": index,
        "pass_id": int(row["pass_id"]),
        "from_md_m": six(row["from_md_m"]),
        "to_md_m": six(row["to_md_m"]),
        "config_id": None if pd.isna(config_id) else config_id,
        "run_id": run_id,
        "state_main": None if pd.isna(row.get("state_main")) else row.get("state_main"),
        "new_length_m": six(row.get("new_length_m")),
        "config": config,
        "calibration": {
            "wob": None if config is None else bool(config.get("calib_wob")),
            "torque": None if config is None else bool(config.get("calib_torque")),
        },
        "tool_run": _record(run.log.get("tool_run"), "run_id", run_id),
        "values": values,
        "quality": {"value": quality, "bits": bits},
    }
    if truth:
        true_rows = _hole_rows(run.truth.get("interval_truth"), hole_id)
        out["has_truth"] = true_rows is not None
        if true_rows is not None:
            match = true_rows[
                (true_rows["pass_id"] == row["pass_id"])
                & (true_rows["from_md_m"] == row["from_md_m"])
                & (true_rows["to_md_m"] == row["to_md_m"])
            ]
            keys = ["hole_id", "pass_id", "from_md_m", "to_md_m"]
            out["truth"] = (
                {name: json_list(match[name].iloc[:1])[0] for name in match.columns.drop(keys)}
                if len(match)
                else None
            )
    return out


# ------------------------------------------------------------------------- paths


def paths(run: RunData, channel: str | None = None) -> dict[str, Any]:
    """Hole paths for the 3D view: the collar and the centre of every depth interval
    in ENU, with the values of one channel of the depth log to colour the path by.

    The positions are those of the measured data (``e_m``, ``n_m``, ``u_m`` of the
    depth log). A log without them is placed along the planned attitude of the hole
    table; without that either, the hole has no positions.
    """
    interval = run.log["interval"]
    if channel is not None and channel not in interval.columns:
        raise NotFound(f"the depth log of run '{run.name}' has no column '{channel}'")
    hole = run.log.get("hole")
    placed = {"e_m", "n_m", "u_m"} <= set(interval.columns)
    holes = []
    low, high = np.inf, -np.inf
    for hole_id, rows in interval.groupby("hole_id", sort=False):
        md = ((rows["from_md_m"] + rows["to_md_m"]) / 2.0).to_numpy(dtype=float)
        plan = _record(hole, "hole_id", hole_id) or {}
        collar = [plan.get(f"collar_{axis}_m") for axis in "enu"]
        if any(v is None for v in collar):
            collar = [plan.get(f"plan_{axis}_m") for axis in "enu"]
        points: np.ndarray | None = None
        if placed and rows[["e_m", "n_m", "u_m"]].notna().all(axis=None):
            points = rows[["e_m", "n_m", "u_m"]].to_numpy(dtype=float)
        elif all(v is not None for v in collar) and plan.get("plan_theta_deg") is not None:
            direction = tangent(plan["plan_theta_deg"], plan.get("plan_az_deg") or 0.0)
            points = np.asarray(collar, dtype=float) + md[:, None] * np.asarray(direction)
        entry: dict[str, Any] = {
            "hole_id": hole_id,
            "config_id": plan.get("config_id"),
            "collar_m": collar if all(v is not None for v in collar) else None,
            "pass_id": json_list(rows["pass_id"]),
            "md_m": json_list(md, rounded=True),
            "points_m": None
            if points is None
            else [json_list(points[:, k], rounded=True) for k in range(3)],
        }
        if channel is not None:
            values = pd.to_numeric(rows[channel], errors="coerce").to_numpy(dtype=float)
            entry["values"] = json_list(values)
            if np.isfinite(values).any():
                low, high = min(low, np.nanmin(values)), max(high, np.nanmax(values))
        holes.append(entry)
    out: dict[str, Any] = {"channel": channel, "holes": holes}
    if channel is not None:
        out["range"] = [six(low), six(high)] if np.isfinite(low) else None
        out["unit"] = display_units([channel])[channel]
    return out


# ----------------------------------------------------------------------- summary


def run_summary(run: RunData) -> dict[str, Any]:
    """What a run holds: its holes, configurations and bit runs, the tables and
    channels that it has, and whether it has truth data."""
    interval = run.log.get("interval")
    sample = run.log.get("sample")
    channels = (
        [
            c
            for c in interval.columns
            if c in CHANNELS and CHANNELS[c].origin != "key" and interval[c].notna().any()
        ]
        if interval is not None
        else []
    )
    manifest = run.manifest
    return {
        "name": run.name,
        "kind": run.kind,
        "engine": manifest.get("engine"),
        "created_utc": manifest.get("created_utc"),
        "version": manifest.get("version"),
        "contract_version": manifest.get("contract_version"),
        "seeds": manifest.get("seeds"),
        "has_truth": bool(run.truth),
        "has_geology": run.grid is not None,
        "has_time_log": sample is not None and len(sample) > 0,
        "has_prediction": run.prediction is not None and len(run.prediction) > 0,
        "tables": {"log": sorted(run.log), "truth": sorted(run.truth)},
        "channels": channels,
        "sample_channels": []
        if sample is None
        else [c for c in sample.columns if c not in ("hole_id", "pass_id", "t_s", "seq")],
        "holes": columns_json(run.log["hole"]) if "hole" in run.log else {},
        "configs": columns_json(run.log["rig_config"]) if "rig_config" in run.log else {},
        "tool_runs": columns_json(run.log["tool_run"]) if "tool_run" in run.log else {},
        "commands": manifest.get("commands", []),
        "prediction_targets": []
        if run.prediction is None or "target" not in run.prediction.columns
        else sorted(run.prediction["target"].dropna().unique()),
    }


# ----------------------------------------------------------------------- geology

# Fields of the rock grid as the 3D view takes them: name -> dtype of the raw array.
GEOLOGY_FIELDS: dict[str, str] = {
    "unit_id": "uint8",
    "is_void": "uint8",
    "ucs_MPa": "float32",
    "abrasivity": "float32",
    "fracture_index": "float32",
}


def structures(features: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Structures of ``geology.features`` of a scenario as shapes: every plane with
    its upward unit normal in ENU (the convention of ``geology.features.plane_normal``),
    so that the view only draws."""
    from mwd_sim.geology.features import plane_normal

    out: list[dict[str, Any]] = []
    for feature in features:
        kind = feature.get("type")
        entry: dict[str, Any] = {"type": kind}
        if kind == "void":
            entry |= {"center_m": list(feature["center_m"]), "radii_m": list(feature["radii_m"])}
        else:
            normal = plane_normal(feature["strike_deg"], feature["dip_deg"])
            entry |= {
                "center_m": list(feature.get("center_m") or feature["point_m"]),
                "normal": [six(v) for v in normal],
                "strike_deg": feature["strike_deg"],
                "dip_deg": feature["dip_deg"],
                # A joint is a disc; a zone or a thin layer is an unbounded plane.
                "radius_m": feature.get("radius_m"),
                "thickness_m": feature.get("thickness_m", feature.get("aperture_m")),
                "unit": feature.get("unit"),
                "filling": feature.get("filling"),
            }
        out.append(entry)
    return out


def grid_info(grid: Any, features: list[dict[str, Any]]) -> dict[str, Any]:
    """A rock grid for the 3D view: origin, cell size, shape, unit names, the fields
    that :func:`grid_field` gives and the structures of the scenario."""
    return {
        "has_truth": True,
        "origin_m": [float(v) for v in grid.origin_m],
        "cell_m": [float(v) for v in grid.cell_m],
        "shape": [int(n) for n in grid.shape],
        "unit_names": list(grid.unit_names),
        "fields": [
            {"name": name, "dtype": dtype, **_field_range(grid, name)}
            for name, dtype in GEOLOGY_FIELDS.items()
        ],
        "order": "C",  # index [east, north, up], the last index runs fastest
        "byte_order": "little",
        "structures": structures(features),
    }


def geology(run: RunData, scenario: dict[str, Any] | None = None) -> dict[str, Any]:
    """The rock grid of a run (truth data)."""
    if run.grid is None:
        return {"has_truth": False}
    features = ((scenario or {}).get("geology") or {}).get("features") or []
    return grid_info(run.grid, features)


def _field_array(grid: Any, name: str) -> np.ndarray:
    from mwd_sim import units

    if name == "ucs_MPa":
        return units.pa_to_mpa(grid.ucs_pa)
    return getattr(grid, name)


def _field_range(grid: Any, name: str) -> dict[str, Any]:
    values = _field_array(grid, name)
    return {"min": six(values.min()), "max": six(values.max())}


def grid_field(grid: Any, name: str) -> bytes:
    """One field of a rock grid as raw bytes: little-endian, C order over the index
    ``[east, north, up]``; ``unit_id`` and ``is_void`` as uint8, the others float32."""
    if name not in GEOLOGY_FIELDS:
        raise NotFound(f"the rock grid has no field '{name}'; fields: {list(GEOLOGY_FIELDS)}")
    dtype = np.dtype(GEOLOGY_FIELDS[name]).newbyteorder("<")
    return np.ascontiguousarray(_field_array(grid, name), dtype=dtype).tobytes(order="C")


def geology_field(run: RunData, name: str) -> bytes:
    """One field of the rock grid of a run (truth data)."""
    if run.grid is None:
        raise NotFound(f"run '{run.name}' has no rock grid")
    return grid_field(run.grid, name)


# --------------------------------------------------------------------- equipment


def _scaled(value: float | None, scale: float) -> float | None:
    return None if value is None else six(value * scale)


def _pair(values: tuple[float, float] | None, scale: float) -> list[float | None] | None:
    return None if values is None else [six(values[0] * scale), six(values[1] * scale)]


def equipment_catalog() -> dict[str, Any]:
    """Equipment profiles, motor options and tools of ``data/`` for the scenario
    form, in the units of the scenario fields (mm, kN, rpm, bar). A value that the
    source does not give is None."""
    from typing import get_args

    from mwd_sim import units
    from mwd_sim.config import ControlMode, Method
    from mwd_sim.equipment.profiles import load_motor_options, load_profiles
    from mwd_sim.equipment.tools import TOOL_KIND, load_tools

    to_rpm = units.S_PER_MIN / units.RAD_PER_REV
    to_bar = 1.0 / units.PA_PER_BAR
    motors = load_motor_options()
    profiles = [
        {
            "profile": p.profile,
            "method": p.method,
            "hole_d_mm": _pair(p.hole_d_range_m, 1e3),
            "feed_force_max_kn": _scaled(p.feed_force_max_n, 1e-3),
            "rpm_max": _scaled(p.rot_speed_max_rad_s, to_rpm),
            "torque_max_nm": _scaled(p.torque_max_nm, 1.0),
            "impact_power_kw": _scaled(p.impact_power_w, 1e-3),
            "impact_freq_hz": _scaled(p.impact_freq_hz, 1.0),
            "impact_pressure_max_bar": _scaled(p.impact_pressure_max_pa, to_bar),
            "motors": [
                {
                    "motor": m.motor,
                    "torque_max_nm": six(m.torque_max_nm),
                    "rpm_max": six(m.rot_speed_max_rad_s * to_rpm),
                    "source": m.source,
                }
                for m in motors.get(p.profile, {}).values()
            ],
            "source": p.source,
            "notes": p.notes,
        }
        for p in load_profiles().values()
    ]
    tools = [
        {
            "tool_id": t.tool_id,
            "kind": t.kind,
            "methods": [m for m, kind in TOOL_KIND.items() if kind == t.kind],
            "series": t.series,
            "variant": t.variant,
            "size_mm": _pair(t.size_range_m, 1e3),
            "wob_kn": _pair(t.wob_range_n, 1e-3),
            "rpm": _pair(t.rot_speed_range_rad_s, to_rpm),
            "source": t.source,
            "notes": t.notes,
        }
        for t in load_tools().values()
    ]
    return {
        "profiles": profiles,
        "tools": tools,
        "methods": list(get_args(Method)),
        "control_modes": list(get_args(ControlMode)),
        "options": scenario_options(),
    }


def scenario_options() -> dict[str, list[str]]:
    """Choices of the enumerated fields of a scenario, read from its models."""
    from typing import get_args

    from mwd_sim import config

    def choices(model: Any, field: str) -> list[str]:
        return [str(v) for v in get_args(model.model_fields[field].annotation)]

    return {
        "unit_classes": choices(config.UnitConfig, "rock_class"),
        "feature_types": [
            choices(model, "type")[0]
            for model in (
                config.FractureZoneConfig,
                config.VoidConfig,
                config.JointConfig,
                config.ThinLayerConfig,
            )
        ],
        "pattern_types": [
            choices(model, "type")[0]
            for model in (
                config.BenchGridPattern,
                config.FaceParallelPattern,
                config.FanPattern,
                config.HoleListPattern,
            )
        ],
        "assignments": [str(v) for v in get_args(config.Assignment)],
        "engine_kinds": choices(config.EngineConfig, "kind"),
        "log_modes": choices(config.LoggerEntry, "log_mode"),
        "interaction_models": choices(config.InteractionConfig, "model"),
    }
