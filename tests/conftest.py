"""Shared fixtures."""

from __future__ import annotations

import atexit
import copy
import shutil
import tempfile
from functools import cache
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml

from mwd_sim.config import Scenario, load_scenario
from mwd_sim.engine import RunResult, run_scenario

SCENARIO_DIR = Path(__file__).resolve().parents[1] / "scenarios"
SCENARIO_FILES = ("bench_rotary.yaml", "drift_percussive.yaml")
V0_SCENARIO_DIR = SCENARIO_DIR / "v0"  # the same two examples in schema 1 (simple_v0)


EXAMPLES = ("bench_rotary", "drift_percussive", "bench_rotary_time", "drift_percussive_time")


@cache
def example(name: str) -> RunResult:
    """An example scenario of scenarios/, run once for the whole test session."""
    return run_scenario(load_scenario(SCENARIO_DIR / f"{name}.yaml"))


SMALL = {
    # The schema 1 examples cut down to a few holes: what most tests of the contract need.
    "bench": ("bench_rotary.yaml", {"rows": 2, "cols": 4}),
    "drift": ("drift_percussive.yaml", {"n_horizontal": 3, "n_vertical": 2}),
}


def small_scenario(name: str, raw: dict[str, Any] | None = None) -> Scenario:
    """The small bench or drift scenario (from ``raw``, if a test has changed it)."""
    file, pattern = SMALL[name]
    raw = copy.deepcopy(load_raw(file)) if raw is None else raw
    raw["pattern"].update(pattern)
    return Scenario.model_validate(raw)


@cache
def small_result(name: str) -> RunResult:
    """The run of a small scenario, made once in a test session. Do not change it."""
    return run_scenario(small_scenario(name))


@cache
def _written(name: str, kind: str) -> Path:
    from mwd_sim.contract.writer import write_run

    result = small_result(name) if name in SMALL else example(name)
    target = Path(tempfile.mkdtemp(prefix="mwd_sim_tests_")) / name
    atexit.register(shutil.rmtree, target.parent, ignore_errors=True)
    write_run(result, target, plots=False, kind=kind)
    return target


def write_example(name: str, target: Path, kind: str = "simulated") -> Path:
    """The run directory of an example (or of a small scenario of ``SMALL``), without
    plots, at ``target``. The run is written once in a test session and copied after
    that: writing the tables of an example takes most of a second."""
    shutil.copytree(_written(name, kind), target, dirs_exist_ok=True)
    return target


def phase1_interval_pr(cfg: Scenario) -> pd.DataFrame:
    """Noise-free penetration rate per interval, aggregated as Phase 1 did: the mean of
    the step rates of each interval (the contract uses eq. L1 instead).

    Columns: ``hole_id``, ``depth_m`` (interval centre), ``pr_m_per_min``.
    """
    from mwd_sim.engine.quasi_static import run_scenario
    from mwd_sim.measurement.logger import RecordGroups

    result = run_scenario(cfg, keep_steps=True)
    interval = {rig.config_id: rig.logger.depth_interval_m for rig in result.rig_configs}
    frames = []
    for hole in result.holes:
        steps = result.steps[hole.hole_id]
        per_record = round(interval[hole.config_id] / cfg.engine.dz_m)
        groups = RecordGroups.build(len(steps.md_m), per_record)
        frames.append(
            pd.DataFrame(
                {
                    "hole_id": hole.hole_id,
                    "depth_m": groups.mean(steps.md_m).round(9),
                    "pr_m_per_min": groups.mean(steps.rop_m_s) * 60.0,
                }
            )
        )
    order = {rig.config_id: i for i, rig in enumerate(result.rig_configs)}
    by_config = sorted(
        zip(result.holes, frames, strict=True), key=lambda x: (order[x[0].config_id], x[0].order)
    )
    return pd.concat([frame for _, frame in by_config], ignore_index=True)


def load_raw(name: str) -> dict[str, Any]:
    """Schema 1 example scenario as a mapping (the Phase 1 tests edit schema 1 fields)."""
    return yaml.safe_load((V0_SCENARIO_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture
def bench_raw() -> dict[str, Any]:
    """Schema 1 bench scenario: two rotary rigs with ``simple_v0``."""
    return copy.deepcopy(load_raw("bench_rotary.yaml"))


@pytest.fixture
def drift_raw() -> dict[str, Any]:
    """Schema 1 drift scenario: two top-hammer rigs with ``simple_v0``."""
    return copy.deepcopy(load_raw("drift_percussive.yaml"))


def deep_update(base: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``updates`` into ``base`` (dict values merge, others replace)."""
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_update(base[key], value)
        else:
            base[key] = value
    return base


ROTARY_RIG: dict[str, Any] = {
    "id": "R1",
    "kind": "rotary",
    "bit_diameter_mm": 251,
    "setpoints": {"feed_force_kn": 250, "rpm": 90},
}
PERCUSSIVE_RIG: dict[str, Any] = {
    "id": "J1",
    "kind": "percussive",
    "hammer": "top",
    "bit_diameter_mm": 45,
    "setpoints": {"percussion_pressure_bar": 200, "feed_pressure_bar": 80},
}


def uniform_raw(**updates: Any) -> dict[str, Any]:
    """Small scenario: one uniform 100 MPa unit, one vertical rotary hole, all effects off."""
    raw: dict[str, Any] = {
        "name": "uniform",
        "seed": 1,
        "geology": {
            "grid": {"origin_m": [0, 0, 0], "size_m": [20, 20, 20], "cell_m": [1, 1, 0.5]},
            "units": {
                "rock": {
                    "class": "medium",
                    "ucs_mean_mpa": 100,
                    "ucs_cv": 0.0,
                    "abrasivity": 0.5,
                    "fracture_index": 0.0,
                }
            },
            "layering": {"ref_point_m": [10, 10], "sequence": [{"unit": "rock"}]},
        },
        "rigs": [copy.deepcopy(ROTARY_RIG)],
        "pattern": {
            "type": "bench_grid",
            "first_collar_m": [10.5, 10.5, 20.0],
            "rows": 1,
            "cols": 1,
            "burden_m": 2.0,
            "spacing_m": 2.0,
            "hole_length_m": 15.0,
        },
        "effects": {
            name: {"enabled": False}
            for name in (
                "control_variation",
                "collar",
                "fracture",
                "void",
                "bit_wear",
                "limits",
                "rod_change",
                "sensor_noise",
            )
        },
        "simulation": {"dz_sim_m": 0.02},
        "logging": {"interval_m": 0.1},
        "output": {"plots": False},
    }
    return deep_update(raw, copy.deepcopy(updates))


KIT_ROTARY: dict[str, Any] = {
    "config_id": "R1-A",
    "profile": "DR410i_MRH10",
    "method": "ROTARY",
    "tool": {"id": "RR_200-229_X30S30", "bit_d_mm": 229},
    "control": {"feed_force_kn": 140, "rpm": 90},
    "limits": {"torque_max_nm": 12000},
}
KIT_TOP_HAMMER: dict[str, Any] = {
    "config_id": "J1-A",
    "profile": "DD422i_RD525_OMS125",
    "method": "TH",
    "tool": {"bit_d_mm": 45},
    "control": {"percussion_pressure_bar": 180, "feed_pressure_bar": 60, "rpm": 180},
}


def kit_raw(**updates: Any) -> dict[str, Any]:
    """Small schema 2 scenario: uniform 100 MPa rock, one vertical rotary hole on a
    profile, ``kit_v1``, all effects off."""
    v1 = uniform_raw()
    raw: dict[str, Any] = {
        "schema_version": 2,
        "name": "kit_uniform",
        "seeds": {"geology": 1},
        "geology": v1["geology"],
        "equipment": [copy.deepcopy(KIT_ROTARY)],
        "pattern": {
            "type": "hole_list",
            "holes": [{"collar_m": [10.5, 10.5, 20.0], "theta_deg": 0, "length_m": 15.0}],
        },
        "engine": {"kind": "quasi_static", "dz_m": 0.01},
        "interaction": {"model": "kit_v1"},
        "effects": {**copy.deepcopy(v1["effects"]), "cuttings": {"enabled": False}},
        "logging": {"depth_interval_m": 0.05},
        "output": {"plots": False},
    }
    return deep_update(raw, copy.deepcopy(updates))


def field_view(result: Any) -> pd.DataFrame:
    """Depth log and truth of a run side by side in the field units and names of Phase 1.

    Measured: ``pr_m_per_min``, pressures in bar, derived ``feed_force_kn`` (``wob_N``)
    and ``torque_nm`` (``torque_bit_Nm``). Truth: ``pr_true_m_per_min``, ``ucs_mpa``,
    ``is_void``, ``wear_factor``, ``se_mpa``.
    """
    log, truth = result.interval, result.interval_truth
    view = pd.DataFrame(
        {
            "hole_id": log["hole_id"],
            "config_id": log["config_id"],
            "run_id": log["run_id"],
            "depth_m": (log["from_md_m"] + log["to_md_m"]) / 2.0,
            "pr_m_per_min": log["rop_m_s"] * 60.0,
            "feed_force_kn": log["wob_N"] / 1e3,
            "torque_nm": log["torque_bit_Nm"],
            "quality": log["quality"],
            "pr_true_m_per_min": truth["rop_true_m_s"] * 60.0,
            "ucs_mpa": truth["ucs_MPa"],
            "unit_name": truth["unit_name"],
            "fracture_index": truth["fracture_index"],
            "is_void": truth["void_frac"] >= 0.5,
            "wear_factor": truth["eta_wear"],
            "se_mpa": truth["se_true_MPa"],
        }
    )
    bar = {
        "p_perc": "percussion_pressure_bar",
        "p_feed_A": "feed_pressure_bar",
        "p_rot_in": "rotation_pressure_bar",
        "p_damp": "damping_pressure_bar",
    }
    for channel, name in bar.items():
        if channel in log.columns:
            view[name] = log[channel] / 1e5
    if "rpm" in log.columns:
        view["rpm"] = log["rpm"]
    if "air_p" in log.columns:
        view["air_pressure_bar"] = (log["air_p"] - 101325.0) / 1e5
    return view
