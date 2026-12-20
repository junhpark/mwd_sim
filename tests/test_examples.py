"""The two example scenarios of scenarios/ (schema 2, equipment profiles, ``kit_v1``):
contract output, checker, reproducibility and what the plots are meant to show."""

from __future__ import annotations

import time
from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mwd_sim.config import load_scenario
from mwd_sim.contract import tables
from mwd_sim.contract.check import check_run
from mwd_sim.contract.writer import write_run
from mwd_sim.engine.quasi_static import RunResult, run_scenario

from .conftest import SCENARIO_DIR, SCENARIO_FILES

KEY = ["hole_id", "pass_id", "from_md_m", "to_md_m"]
NAMES = tuple(name.removesuffix(".yaml") for name in SCENARIO_FILES)


@cache
def example(name: str) -> RunResult:
    return run_scenario(load_scenario(SCENARIO_DIR / f"{name}.yaml"))


def view(result: RunResult) -> pd.DataFrame:
    return result.interval.merge(result.interval_truth, on=KEY, validate="one_to_one")


@pytest.mark.parametrize("name", NAMES)
def test_example_writes_contract_tables_that_pass_the_checker(name: str, tmp_path: Path) -> None:
    result = example(name)
    for table, frame in result.log.items():
        assert tables.validate(table, frame) == [], table
    for table, frame in result.truth.items():
        assert tables.validate(table, frame) == [], table
    write_run(result, tmp_path, plots=False)
    _, report = check_run(tmp_path)
    assert [f for f in report.findings if f.severity == "error"] == []
    # Spiked sensor values are the only findings.
    assert {f.check for f in report.findings} <= {"range"}


@pytest.mark.parametrize("name", NAMES)
def test_example_gives_byte_identical_csv_for_the_same_seeds(name: str, tmp_path: Path) -> None:
    cfg = load_scenario(SCENARIO_DIR / f"{name}.yaml")
    write_run(example(name), tmp_path / "a", plots=False)
    write_run(run_scenario(cfg), tmp_path / "b", plots=False)
    files = sorted(p.relative_to(tmp_path / "a") for p in (tmp_path / "a").rglob("*.csv"))
    assert {str(f.parent) for f in files} == {"log", "truth"}
    for file in files:
        assert (tmp_path / "a" / file).read_bytes() == (tmp_path / "b" / file).read_bytes(), file


def test_bench_example_shape() -> None:
    result = example("bench_rotary")
    log = result.interval
    assert len(result.holes) == 96
    assert len(log) == 96 * 300  # 15 m holes at 0.05 m
    assert log["config_id"].unique().tolist() == ["R1-A", "R2-A"]
    rigs = result.log["rig_config"].set_index("config_id")
    assert (rigs["profile"] == "DR410i_MRH10").all()
    assert (rigs["bit_d_nominal_m"] == 0.229).all()
    assert (rigs["method"] == "ROTARY").all()
    # One pipe is added after the first pass of 10 m.
    events = result.log["event"]
    changes = events[events["type"] == "rod_change"]
    assert len(changes) == 96
    assert changes["md_start_m"].to_numpy() == pytest.approx(10.0)
    assert set(log["rod_count"]) == {1, 2}
    assert len(result.log["tool_run"]) >= 2
    assert len(result.log["label"]) > 0
    assert set(result.truth["event_truth"]["type"]) >= {"unit_boundary", "void"}


def test_drift_example_shape() -> None:
    result = example("drift_percussive")
    log = result.interval
    assert len(result.holes) == 42
    assert len(log) == 42 * 200  # 4 m holes at 0.02 m
    rigs = result.log["rig_config"].set_index("config_id")
    assert rigs.index.tolist() == ["J1-B1", "J1-B2"]
    assert (rigs["profile"] == "DD422i_RD525_OMS125").all()
    assert rigs["boom_id"].tolist() == ["B1", "B2"]
    assert (rigs["method"] == "TH").all()
    for channel in ("p_perc", "freq_hz", "p_feed_A", "p_rot_in", "rpm", "work_impact_J"):
        assert log[channel].notna().mean() > 0.98, channel
    theta = result.log["hole"]["plan_theta_deg"]
    assert theta.to_numpy() == pytest.approx(90.0)


@pytest.mark.parametrize("name", NAMES)
def test_example_log_changes_at_layer_boundaries(name: str) -> None:
    """Harder units drill slower and take more specific energy (truth side)."""
    both = view(example(name))
    plain = both[(both["state_true"] == "DRILL") & (both["fracture_index"] < 0.3)]
    by_unit = plain.groupby("unit_name")[["ucs_MPa", "rop_true_m_s", "se_true_MPa"]].mean()
    by_unit = by_unit.sort_values("ucs_MPa")
    assert by_unit.index.tolist() == ["soft", "medium", "hard"]
    assert (np.diff(by_unit["rop_true_m_s"]) < 0).all()
    assert (np.diff(by_unit["se_true_MPa"]) > 0).all()
    # The measured rate follows the true one where the sensor did not fail.
    good = plain[plain["rop_m_s"].notna()]
    ratio = good["rop_m_s"] / good["rop_true_m_s"]
    assert ratio.median() == pytest.approx(1.0, abs=0.01)
    assert ratio.between(0.7, 1.3).mean() > 0.99


@pytest.mark.parametrize("name", NAMES)
def test_example_values_stay_inside_the_operating_limits(name: str) -> None:
    result = example(name)
    both = view(result)
    for rig in result.rig_configs:
        rows = both[both["config_id"] == rig.config_id]
        assert rows["rop_true_m_s"].max() <= rig.limits.feed_speed_max_m_s * (1 + 1e-9)
        assert rows["wob_true_N"].min() >= 0
        assert rows["wear_w"].min() >= 0
        assert rows["eta_wear"].between(0, 1).all()
    for run_id, rows in both.groupby("run_id"):
        for _, hole in rows.groupby("hole_id", sort=False):
            assert (np.diff(hole["wear_w"]) >= 0).all(), run_id


def test_bench_example_runs_within_the_time_budget() -> None:
    """Completion criterion of docs/PHASE2.md: 96 holes at 0.05 m in under 5 s."""
    cfg = load_scenario(SCENARIO_DIR / "bench_rotary.yaml")
    start = time.perf_counter()
    result = run_scenario(cfg)
    elapsed = time.perf_counter() - start
    assert len(result.interval) == 28_800
    assert elapsed < 5.0
