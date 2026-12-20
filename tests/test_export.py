from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from mwd_sim.config import Scenario, load_scenario
from mwd_sim.drilling.simulate import SimulationResult, run_scenario
from mwd_sim.io.export import HOLE_COLUMNS, holes_table, write_outputs
from mwd_sim.io.plots import select_hole_ids

from .conftest import uniform_raw

MWD_COLUMNS_ROTARY = [
    "record_id", "hole_id", "rig_id", "bit_id", "operator_id",
    "x_m", "y_m", "z_m", "depth_m", "time_s",
    "pr_m_per_min", "feed_force_kn", "rpm", "torque_nm", "air_pressure_bar", "event",
]  # fmt: skip
MWD_COLUMNS_PERCUSSIVE = [
    "record_id", "hole_id", "rig_id", "bit_id", "operator_id",
    "x_m", "y_m", "z_m", "depth_m", "time_s",
    "pr_m_per_min", "percussion_pressure_bar", "feed_pressure_bar",
    "rotation_pressure_bar", "damping_pressure_bar", "event",
]  # fmt: skip
TRUTH_COLUMNS = [
    "record_id", "unit_id", "unit_name", "ucs_mpa", "abrasivity", "fracture_index",
    "is_void", "wear_factor", "se_mpa", "pr_true_m_per_min",
]  # fmt: skip


def small_bench(raw: dict[str, Any]) -> Scenario:
    raw["pattern"].update({"rows": 2, "cols": 4})
    return Scenario.model_validate(raw)


def small_drift(raw: dict[str, Any]) -> Scenario:
    raw["pattern"].update({"n_horizontal": 3, "n_vertical": 2})
    return Scenario.model_validate(raw)


@pytest.fixture
def bench_result(bench_raw: dict[str, Any]) -> SimulationResult:
    return run_scenario(small_bench(bench_raw))


def test_all_files_are_written(bench_result: SimulationResult, tmp_path: Path) -> None:
    paths = write_outputs(bench_result, tmp_path / "run", plots=False)
    names = {p.name for p in (tmp_path / "run").iterdir()}
    assert names == {
        "mwd.csv", "truth.csv", "holes.csv", "geology.npz", "scenario.yaml", "manifest.json",
    }  # fmt: skip
    assert set(paths) == {"mwd", "truth", "holes", "geology", "scenario", "manifest"}


def test_csv_columns_and_record_ids(bench_result: SimulationResult, tmp_path: Path) -> None:
    write_outputs(bench_result, tmp_path, plots=False)
    mwd = pd.read_csv(tmp_path / "mwd.csv", keep_default_na=False, na_values=[""])
    truth = pd.read_csv(tmp_path / "truth.csv")
    holes = pd.read_csv(tmp_path / "holes.csv")
    assert list(mwd.columns) == MWD_COLUMNS_ROTARY
    assert list(truth.columns) == TRUTH_COLUMNS
    assert list(holes.columns) == list(HOLE_COLUMNS)
    assert len(mwd) == len(truth) == 8 * 150
    assert mwd["record_id"].tolist() == truth["record_id"].tolist() == list(range(len(mwd)))
    assert len(holes) == 8
    assert set(mwd["hole_id"]) == set(holes["hole_id"])
    assert truth["is_void"].dtype == bool


def test_percussive_columns(drift_raw: dict[str, Any], tmp_path: Path) -> None:
    write_outputs(run_scenario(small_drift(drift_raw)), tmp_path, plots=False)
    assert list(pd.read_csv(tmp_path / "mwd.csv").columns) == MWD_COLUMNS_PERCUSSIVE
    assert list(pd.read_csv(tmp_path / "truth.csv").columns) == TRUTH_COLUMNS


def test_floats_have_six_significant_digits(bench_result: SimulationResult, tmp_path: Path) -> None:
    write_outputs(bench_result, tmp_path, plots=False)
    lines = (tmp_path / "mwd.csv").read_text().splitlines()
    assert "\r" not in (tmp_path / "mwd.csv").read_text()
    pr_index = lines[0].split(",").index("pr_m_per_min")
    for line in lines[1:200]:
        digits = line.split(",")[pr_index].replace(".", "").replace("-", "").lstrip("0")
        assert len(digits.split("e")[0]) <= 6
    mwd = pd.read_csv(tmp_path / "mwd.csv")
    assert np.allclose(mwd["pr_m_per_min"], bench_result.mwd["pr_m_per_min"], rtol=1e-5)


def test_same_seed_gives_byte_identical_csv(bench_raw: dict[str, Any], tmp_path: Path) -> None:
    cfg = small_bench(bench_raw)
    write_outputs(run_scenario(cfg), tmp_path / "a", plots=False)
    write_outputs(run_scenario(cfg), tmp_path / "b", plots=False)
    for name in ("mwd.csv", "truth.csv", "holes.csv", "scenario.yaml"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    write_outputs(run_scenario(cfg.model_copy(update={"seed": 43})), tmp_path / "c", plots=False)
    assert (tmp_path / "a" / "mwd.csv").read_bytes() != (tmp_path / "c" / "mwd.csv").read_bytes()


def test_geology_npz_contents(bench_result: SimulationResult, tmp_path: Path) -> None:
    write_outputs(bench_result, tmp_path, plots=False)
    with np.load(tmp_path / "geology.npz") as data:
        assert data["unit_id"].shape == (80, 50, 64)
        assert data["ucs_mpa"].shape == (80, 50, 64)
        assert np.allclose(data["ucs_mpa"], bench_result.grid.ucs_pa / 1e6, rtol=1e-6)
        assert data["is_void"].sum() == bench_result.grid.is_void.sum() > 0
        assert data["cell_m"].tolist() == [1.0, 1.0, 0.25]
        assert data["origin_m"].tolist() == [0.0, 0.0, 0.0]
        assert data["unit_names"].tolist() == ["soft", "medium", "hard"]


def test_scenario_yaml_reloads_to_the_same_scenario(
    bench_result: SimulationResult, tmp_path: Path
) -> None:
    write_outputs(bench_result, tmp_path, plots=False)
    reloaded = load_scenario(tmp_path / "scenario.yaml")
    assert reloaded == bench_result.scenario
    text = (tmp_path / "scenario.yaml").read_text()
    assert "wear_length_m" in text  # defaults are written out


def test_manifest(bench_result: SimulationResult, tmp_path: Path) -> None:
    write_outputs(bench_result, tmp_path, plots=False)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["seed"] == 42
    assert manifest["scenario"] == "bench_rotary"
    assert manifest["rows"] == {"mwd": 1200, "truth": 1200, "holes": 8}
    assert manifest["version"]
    assert manifest["created_utc"].endswith("+00:00")
    assert "mwd.csv" in manifest["files"]


@pytest.mark.parametrize("name", ["bench", "drift"])
def test_plots_are_written(
    name: str, bench_raw: dict[str, Any], drift_raw: dict[str, Any], tmp_path: Path
) -> None:
    cfg = small_bench(bench_raw) if name == "bench" else small_drift(drift_raw)
    result = run_scenario(cfg.model_copy(update={"output": cfg.output.model_copy(
        update={"max_hole_logs": 2}
    )}))  # fmt: skip
    paths = write_outputs(result, tmp_path)
    plots = sorted(p.name for p in paths["plots"].iterdir())
    last = result.holes[-1].hole_id
    assert plots == ["hole_H001.png", f"hole_{last}.png", "plan.png", "section.png"]
    assert all((paths["plots"] / p).stat().st_size > 5000 for p in plots)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert "plots/section.png" in manifest["files"]


def test_plots_follow_scenario_setting_and_override(tmp_path: Path) -> None:
    result = run_scenario(Scenario.model_validate(uniform_raw()))  # output.plots: false
    assert "plots" not in write_outputs(result, tmp_path / "off")
    assert not (tmp_path / "off" / "plots").exists()
    paths = write_outputs(result, tmp_path / "on", plots=True)
    assert (paths["plots"] / "section.png").exists()


def test_select_hole_ids(bench_raw: dict[str, Any]) -> None:
    result = run_scenario(small_bench(bench_raw))
    assert select_hole_ids(result, 0) == []
    assert select_hole_ids(result, 3) == ["H001", "H005", "H008"]
    assert len(select_hole_ids(result, 50)) == 8


def test_holes_table(bench_result: SimulationResult) -> None:
    holes = holes_table(bench_result)
    assert holes["rig_id"].tolist() == ["R1", "R1", "R2", "R2"] * 2
    assert holes["operator_id"].tolist() == ["OP1", "OP1", "OP2", "OP2"] * 2
    assert (holes["length_m"] == 15.0).all()
    assert (holes["dir_z"] == -1.0).all()
