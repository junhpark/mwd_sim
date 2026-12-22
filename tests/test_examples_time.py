"""The two time-domain examples of scenarios/ (docs/PHASE3.md, work item 12): contract
output, checker, reproducibility, the time log plot and the run time."""

from __future__ import annotations

import shutil
import time
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml

from mwd_sim.config import Scenario, load_scenario
from mwd_sim.contract import tables
from mwd_sim.contract.check import check_run
from mwd_sim.contract.reader import read_run
from mwd_sim.contract.writer import write_run
from mwd_sim.engine import RunResult, run_scenario
from mwd_sim.io.plots import plot_time_log, write_plots

from .conftest import SCENARIO_DIR

NAMES = ("drift_percussive_time", "bench_rotary_time")


@cache
def example(name: str) -> RunResult:
    return run_scenario(load_scenario(SCENARIO_DIR / f"{name}.yaml"))


def one_hole(name: str) -> dict[str, Any]:
    """The example as a mapping, cut down to its first hole and without plots."""
    raw = yaml.safe_load((SCENARIO_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
    if raw["pattern"]["type"] == "face_parallel":
        raw["pattern"].update(n_horizontal=1, n_vertical=1)
    else:
        raw["pattern"].update(rows=1, cols=1)
    raw["output"] = {"plots": False}
    return raw


def drilling_time_s(result: RunResult) -> float:
    """Simulated time on the holes, from the first to the last sample of each."""
    t = result.log["sample"].groupby("hole_id")["t_s"]
    return float((t.max() - t.min()).sum())


@pytest.mark.parametrize("name", NAMES)
def test_example_writes_contract_tables_that_pass_the_checker(name: str, tmp_path: Path) -> None:
    result = example(name)
    assert result.scenario.engine.kind == "time_domain"
    for table, frame in result.log.items():
        assert tables.validate(table, frame) == [], table
    for table, frame in result.truth.items():
        assert tables.validate(table, frame) == [], table
    paths = write_run(result, tmp_path, plots=False)
    assert {"sample", "sample_truth", "interval"} <= set(paths)
    _, report = check_run(tmp_path)
    assert report.errors == ()
    assert report.quality_changed == 0


def test_drift_example_shape() -> None:
    result = example("drift_percussive_time")
    assert len(result.holes) == 6
    assert len(result.interval) == 6 * 200  # 4 m holes at 0.02 m
    rigs = result.log["rig_config"].set_index("config_id")
    assert rigs.index.tolist() == ["J1-B1"]
    assert rigs.loc["J1-B1", "method"] == "TH"
    assert rigs.loc["J1-B1", "log_mode"] == "time+depth"
    sample = result.log["sample"]
    assert set(sample["hole_id"]) == {hole.hole_id for hole in result.holes}
    states = result.truth["sample_truth"]["state_true"]
    assert {"COLLAR", "DRILL"} <= set(states)
    events = result.log["event"]
    assert (events["type"] == "collar").sum() == 6
    # One clock for the boom: the holes follow each other in time.
    starts = sample.groupby("hole_id", sort=False)["t_s"].min()
    assert starts.is_monotonic_increasing


def test_bench_example_shape() -> None:
    result = example("bench_rotary_time")
    assert len(result.holes) == 2
    assert len(result.interval) == 2 * 300  # 15 m holes at 0.05 m
    events = result.log["event"]
    changes = events[events["type"] == "rod_change"]
    assert len(changes) == 2
    assert changes["md_start_m"].to_numpy() == pytest.approx(10.0, abs=0.01)
    assert (changes["t_end_s"] - changes["t_start_s"]).to_numpy() == pytest.approx(90.0, abs=0.5)
    assert set(result.interval["rod_count"]) == {1, 2}
    # The first hole crosses the void: free advance stopped by a limit of the controller.
    first = events[events["hole_id"] == result.holes[0].hole_id]
    assert "limit" in set(first["type"])
    truth = result.truth["event_truth"]
    assert "void" in set(truth["type"])


def test_example_gives_byte_identical_csv_for_the_same_seeds(tmp_path: Path) -> None:
    cfg = Scenario.model_validate(one_hole("drift_percussive_time"))
    write_run(run_scenario(cfg), tmp_path / "a", plots=False)
    write_run(run_scenario(cfg), tmp_path / "b", plots=False)
    files = sorted(p.relative_to(tmp_path / "a") for p in (tmp_path / "a").rglob("*.csv"))
    assert {"log/sample.csv", "truth/sample_truth.csv"} <= {str(f) for f in files}
    for file in files:
        assert (tmp_path / "a" / file).read_bytes() == (tmp_path / "b" / file).read_bytes(), file


def test_time_log_plots_are_written(tmp_path: Path) -> None:
    result = example("bench_rotary_time")
    paths = write_plots(result, tmp_path / "plots", max_hole_logs=1)
    names = [p.name for p in paths]
    assert names == ["section.png", "plan.png", "hole_H001.png", "time_H001.png"]
    assert all(p.stat().st_size > 5000 for p in paths)
    with pytest.raises(ValueError, match="no time log for hole 'H999'"):
        plot_time_log(result, "H999", tmp_path / "none.png")


def test_time_log_plot_from_a_run_directory_without_truth(tmp_path: Path) -> None:
    result = run_scenario(Scenario.model_validate(one_hole("drift_percussive_time")))
    write_run(result, tmp_path / "run", plots=False)
    shutil.copytree(tmp_path / "run" / "log", tmp_path / "site" / "log")
    path = plot_time_log(read_run(tmp_path / "site"), "H001", tmp_path / "time.png")
    assert path.stat().st_size > 5000


def test_quasi_static_run_has_no_time_log_plot(tmp_path: Path) -> None:
    raw = one_hole("drift_percussive_time")
    raw["engine"] = {"kind": "quasi_static", "dz_m": 0.01}
    raw["equipment"][0]["logger"] = {"log_mode": "depth"}
    result = run_scenario(Scenario.model_validate(raw))
    names = [p.name for p in write_plots(result, tmp_path, max_hole_logs=1)]
    assert names == ["section.png", "plan.png", "hole_H001.png"]


def test_face_hole_runs_faster_than_real_time() -> None:
    """Completion criterion of docs/PHASE3.md: one 4 m face hole in less than the time
    it takes to drill."""
    cfg = Scenario.model_validate(one_hole("drift_percussive_time"))
    start = time.perf_counter()
    result = run_scenario(cfg)
    elapsed = time.perf_counter() - start
    assert result.interval["to_md_m"].max() == pytest.approx(4.0)
    assert elapsed < drilling_time_s(result)


def test_bench_hole_of_20_m_runs_within_a_minute() -> None:
    """Completion criterion of docs/PHASE3.md: one 20 m bench hole in under a minute."""
    raw = one_hole("bench_rotary_time")
    raw["geology"]["grid"]["size_m"] = [20, 12, 21]
    raw["geology"]["features"] = []
    raw["pattern"].update(first_collar_m=[7.0, 6.0, 21.0], hole_length_m=20.0)
    start = time.perf_counter()
    result = run_scenario(Scenario.model_validate(raw))
    elapsed = time.perf_counter() - start
    assert result.interval["to_md_m"].max() == pytest.approx(20.0)
    assert elapsed < 60.0
