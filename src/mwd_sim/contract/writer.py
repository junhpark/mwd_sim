"""Write a run in the form of the data contract (docs/DATA_CONTRACT.md §2).

``log/`` takes what a logger and the site records know, ``truth/`` what only the
simulator knows. CSV files are UTF-8 with six significant digits, so the same scenario
and seeds give the same bytes. ``manifest.json`` lists every file with its SHA-256 and,
for tables, the number of rows.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import yaml

from mwd_sim import __version__, units
from mwd_sim.contract import CONTRACT_VERSION, tables
from mwd_sim.equipment.rig_config import TIME_DOMAIN_CHANNELS, Mechanism, RigConfig
from mwd_sim.geology.grid import RockGrid

if TYPE_CHECKING:
    from mwd_sim.engine.run import RunResult

FLOAT_FORMAT = "%.6g"  # six significant digits
TIME_FORMAT = "%.3f"  # elapsed time of the time log: the sample spacing must survive


def _float_text(values: pd.Series) -> np.ndarray:
    """A float column as its text in the CSV; missing values stay missing.

    The text is that of ``to_csv(float_format=FLOAT_FORMAT)``. pandas formats a float
    column value by value through several function calls, which took most of the time
    of writing a run; formatting the column here is about three times as fast.
    """
    array = values.to_numpy(dtype=float, na_value=np.nan)
    text = np.array([FLOAT_FORMAT % value for value in array.tolist()], dtype=object)
    text[np.isnan(array)] = np.nan
    return text


def write_table(name: str, frame: pd.DataFrame, root: Path) -> Path:
    """Write one table of the contract below ``root`` and return its path.

    The elapsed time ``t_s`` of the time log is written with three decimals: with six
    significant digits a spacing of 0.1 s would vanish after 100,000 s.
    """
    path = root / tables.SCHEMAS[name].file
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = tables.conform(name, frame)
    if "t_s" in frame.columns:
        frame["t_s"] = frame["t_s"].map(lambda value: TIME_FORMAT % value)
    frame = pd.DataFrame(
        {
            column: _float_text(frame[column]) if frame[column].dtype.kind == "f" else frame[column]
            for column in frame.columns
        },
        columns=frame.columns,
    )
    frame.to_csv(
        path, index=False, float_format=FLOAT_FORMAT, lineterminator="\n", encoding="utf-8"
    )
    return path


def _plain(value: Any) -> Any:
    """YAML-friendly copy: tuples to lists, numpy scalars to Python numbers."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, np.generic):
        return value.item()
    return value


def _mechanism_dict(mechanism: Mechanism) -> dict[str, Any]:
    return _plain(asdict(mechanism))


def rig_config_document(rig: RigConfig, installed: list[str]) -> dict[str, Any]:
    """Contents of ``log/rig_config/<config_id>.yaml``: nominal values with their source."""

    def bound(b: Any) -> Any:
        return None if b is None else {"value": b.value, "source": b.source}

    limits = {
        name: bound(getattr(rig.limits, name))
        for name in (
            "feed_force_min_n",
            "feed_force_max_n",
            "rot_speed_min_rad_s",
            "rot_speed_max_rad_s",
            "torque_max_nm",
            "rot_power_max_w",
            "impact_pressure_min_pa",
            "impact_pressure_max_pa",
        )
    }
    limits["feed_speed_max_m_s"] = rig.limits.feed_speed_max_m_s
    nominal = _mechanism_dict(rig.nominal)
    del nominal["wear"]  # wear coefficients belong to the simulator: truth only
    if rig.method == "DTH":
        # The hammer performance of a DTH configuration is an assumed table: truth only.
        nominal["impact"] = None
    if rig.nominal_dyn is not None:
        nominal["time_domain"] = asdict(rig.nominal_dyn)
    return _plain(
        {
            "config_id": rig.config_id,
            "rig_id": rig.rig_id,
            "method": rig.method,
            "profile": rig.profile.profile if rig.profile else None,
            "profile_source": rig.profile.source if rig.profile else None,
            "tool": rig.tool.tool_id if rig.tool else None,
            "bit_d_nominal_m": rig.bit_d_m,
            "control": dict(rig.control),
            "limits": limits,
            "nominal": nominal,
            "provenance": rig.provenance,
            "channels": {
                name: {
                    "installed": name in installed,
                    "range": list(spec.range),
                    "resolution": spec.resolution,
                    "source": spec.source,
                    "assumed": spec.assumed,
                }
                for name, spec in rig.sensors.items()
            },
        }
    )


def rig_truth_document(rigs: list[RigConfig]) -> dict[str, Any]:
    """Contents of ``truth/rig_truth.yaml``: the actual mechanism and sensor gains."""
    out: dict[str, Any] = {}
    for rig in rigs:
        entry = rig.entry
        out[rig.config_id] = {
            "actual": _mechanism_dict(rig.actual),
            "sensor_gain": {name: spec.gain for name, spec in rig.sensors.items()},
            "simple_v0": None
            if entry is None or entry.simple_v0 is None
            else entry.simple_v0.model_dump(mode="json"),
        }
        if rig.actual_dyn is not None:
            # Time-domain engine only: actual dynamics and the generic coefficients of the
            # controller and the logger (assumed, docs/PHYSICS.md section 14).
            out[rig.config_id]["actual"]["time_domain"] = asdict(rig.actual_dyn)
            out[rig.config_id]["control"] = dict(rig.tuning)
            out[rig.config_id]["sensor_chain"] = {
                name: {
                    "gain": spec.gain,
                    "offset": spec.offset,
                    "tau_s": spec.tau_s,
                    "delay_s": spec.delay_s,
                    "noise_cv": spec.noise_cv,
                }
                for name, spec in rig.sensors.items()
                if name in TIME_DOMAIN_CHANNELS[rig.method]
            }
    return _plain(out)


def write_geology(grid: RockGrid, path: Path) -> None:
    np.savez_compressed(
        path,
        unit_id=grid.unit_id,
        ucs_MPa=units.pa_to_mpa(grid.ucs_pa).astype(np.float32),
        abrasivity=grid.abrasivity.astype(np.float32),
        fracture_index=grid.fracture_index.astype(np.float32),
        is_void=grid.is_void,
        origin_m=np.asarray(grid.origin_m),
        cell_m=np.asarray(grid.cell_m),
        unit_names=np.asarray(grid.unit_names),
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_yaml(data: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )


RUN_KINDS = ("simulated", "manual", "imported")


def write_run(
    result: RunResult,
    out_dir: str | Path,
    plots: bool | None = None,
    kind: str = "simulated",
) -> dict[str, Path]:
    """Write every output file into ``out_dir`` and return the paths by name.

    ``plots`` overrides ``output.plots`` of the scenario when given. ``kind`` goes to
    the manifest: ``simulated`` or, for a run of manual control, ``manual``.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cfg = result.scenario
    paths: dict[str, Path] = {}
    rows: dict[str, int] = {}
    for side in (result.log, result.truth):
        for name, frame in side.items():
            paths[name] = write_table(name, frame, out)
            rows[name] = len(frame)

    interval = result.log["interval"]
    for rig in result.rig_configs:
        own = interval[interval["config_id"] == rig.config_id]
        installed = [c for c in own.columns if c in rig.sensors and own[c].notna().any()]
        if rig.time_domain:
            # The logger of the time-domain engine records what the configuration installs,
            # the depth sensor included, whether or not a value came through.
            installed = [*rig.installed, "md_m", "rop_m_s"]
        path = out / "log" / "rig_config" / f"{rig.config_id}.yaml"
        _write_yaml(rig_config_document(rig, installed), path)
        paths[f"rig_config/{rig.config_id}"] = path
    paths["rig_truth"] = out / "truth" / "rig_truth.yaml"
    _write_yaml(rig_truth_document(result.rig_configs), paths["rig_truth"])
    paths["geology"] = out / "truth" / "geology.npz"
    write_geology(result.grid, paths["geology"])
    paths["scenario"] = out / "scenario.yaml"
    _write_yaml(cfg.to_dict(), paths["scenario"])

    if cfg.output.plots if plots is None else plots:
        from mwd_sim.io.plots import write_plots

        for path in write_plots(result, out / "plots"):
            paths[f"plots/{path.name}"] = path

    paths["manifest"] = write_manifest(
        out,
        paths,
        rows,
        {
            "scenario": cfg.name,
            "kind": kind,
            "engine": cfg.engine.kind,
            "seeds": cfg.seeds.model_dump(mode="json"),
            "grid_shape": list(result.grid.shape),
            # What became of the commands by time (docs/PHASE4.md, design 5).
            **({"commands": result.commands} if result.commands else {}),
        },
    )
    return paths


def write_manifest(
    out: Path, paths: dict[str, Path], rows: dict[str, int], extra: dict[str, Any]
) -> Path:
    """Write ``manifest.json``: package and contract version, ``extra`` and every file
    with its SHA-256 and, for tables, the number of rows."""
    files = {}
    for name, path in sorted(paths.items(), key=lambda item: item[1].as_posix()):
        info: dict[str, Any] = {"sha256": _sha256(path)}
        if name in rows:
            info = {"rows": rows[name], **info}
        files[path.relative_to(out).as_posix()] = info
    manifest = {
        "package": "mwd-sim",
        "version": __version__,
        "contract_version": CONTRACT_VERSION,
        **extra,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": files,
    }
    path = out / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path
