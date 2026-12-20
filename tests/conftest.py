"""Shared fixtures."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml

from mwd_sim.config import Scenario

SCENARIO_DIR = Path(__file__).resolve().parents[1] / "scenarios"
SCENARIO_FILES = ("bench_rotary.yaml", "drift_percussive.yaml")
V0_SCENARIO_DIR = SCENARIO_DIR  # schema 1 examples


def phase1_interval_pr(cfg: Scenario) -> pd.DataFrame:
    """Noise-free penetration rate per interval, aggregated as Phase 1 did.

    Columns: ``hole_id``, ``depth_m`` (interval centre), ``pr_m_per_min``.
    """
    from mwd_sim.drilling.simulate import run_scenario

    result = run_scenario(cfg)
    frame = result.mwd[["hole_id", "depth_m"]].copy()
    frame["depth_m"] = frame["depth_m"].round(9)
    frame["pr_m_per_min"] = result.truth["pr_true_m_per_min"].to_numpy()
    return frame


def load_raw(name: str) -> dict[str, Any]:
    return yaml.safe_load((SCENARIO_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture
def bench_raw() -> dict[str, Any]:
    return copy.deepcopy(load_raw("bench_rotary.yaml"))


@pytest.fixture
def drift_raw() -> dict[str, Any]:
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
        "effects": copy.deepcopy(v1["effects"]),
        "logging": {"depth_interval_m": 0.05},
        "output": {"plots": False},
    }
    return deep_update(raw, copy.deepcopy(updates))
