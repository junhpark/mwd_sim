"""Tests for the data contract: table schemas, writer, reader, quality rules, labels.

The writer tests are ported from the Phase 1 tests of ``io/export.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import yaml

from mwd_sim.config import LabelSpec, Scenario, load_scenario
from mwd_sim.contract import CONTRACT_VERSION, tables
from mwd_sim.contract.reader import read_run, read_table
from mwd_sim.contract.writer import write_run, write_table
from mwd_sim.engine.quasi_static import RunResult, run_scenario
from mwd_sim.io.plots import select_hole_ids, write_plots
from mwd_sim.measurement import quality as q
from mwd_sim.measurement.channels import (
    DERIVED_CHANNELS,
    MEASURED_ORDER,
    SENSOR_CHANNELS,
    WORK_COLUMNS,
)

from .conftest import (
    PERCUSSIVE_RIG,
    kit_raw,
    small_result,
    small_scenario,
    uniform_raw,
    write_example,
)

LOG_FILES = {
    "log/rig_config.csv",
    "log/hole.csv",
    "log/survey.csv",
    "log/tool_run.csv",
    "log/event.csv",
    "log/interval.csv",
}
TRUTH_FILES = {
    "truth/geology.npz",
    "truth/rig_truth.yaml",
    "truth/interval_truth.csv",
    "truth/event_truth.csv",
    "truth/tool_truth.csv",
}
INTERVAL_KEY = ["hole_id", "pass_id", "from_md_m", "to_md_m"]


def small_bench(raw: dict[str, Any]) -> Scenario:
    return small_scenario("bench", raw)


def small_drift(raw: dict[str, Any]) -> Scenario:
    return small_scenario("drift", raw)


def schema2_raw(**updates: Any) -> dict[str, Any]:
    """One rotary hole on a profile with the Phase 1 model, all effects off."""
    return kit_raw(interaction={"model": "simple_v0"}, **updates)


def files_below(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def bench_result() -> RunResult:
    """The small bench run, shared by the tests of a session: it is not to be changed."""
    return small_result("bench")


@pytest.fixture
def drift_result() -> RunResult:
    return small_result("drift")


# ----------------------------------------------------------------------- schemas


def test_schema_files_are_split_into_log_and_truth() -> None:
    for schema in tables.SCHEMAS.values():
        assert schema.file.startswith(f"{schema.side}/")
        assert set(schema.key) <= set(schema.column_names)
        assert all(not schema.column(k).nullable for k in schema.key)
    assert set(tables.LOG_TABLES) == {
        "rig_config", "hole", "survey", "tool_run", "event", "interval", "label",
    }  # fmt: skip
    assert set(tables.TRUTH_TABLES) == {"interval_truth", "event_truth", "tool_truth"}


def test_no_measured_column_name_is_a_truth_column_name() -> None:
    log_names = set(SENSOR_CHANNELS)
    for name in tables.LOG_TABLES:
        log_names |= set(tables.SCHEMAS[name].column_names)
    truth_names: set[str] = set()
    for name in tables.TRUTH_TABLES:
        truth_names |= set(tables.SCHEMAS[name].column_names)
    assert log_names & truth_names <= tables.SHARED_COLUMNS
    # The shared names are identifiers, positions and kinds, never a measured value.
    assert not tables.SHARED_COLUMNS & (set(SENSOR_CHANNELS) | set(DERIVED_CHANNELS))


@pytest.mark.parametrize("name", ["bench", "drift"])
def test_tables_of_a_run_conform(
    name: str, bench_result: RunResult, drift_result: RunResult
) -> None:
    result = bench_result if name == "bench" else drift_result
    assert set(result.log) == set(tables.LOG_TABLES) - {"label"}
    assert set(result.truth) == set(tables.TRUTH_TABLES)
    for side in (result.log, result.truth):
        for table, frame in side.items():
            conformed = tables.conform(table, frame)
            assert tables.validate(table, conformed) == []
            key = list(tables.SCHEMAS[table].key)
            assert not conformed.duplicated(key).any()
    log_columns = {c for frame in result.log.values() for c in frame.columns}
    truth_columns = {c for frame in result.truth.values() for c in frame.columns}
    assert log_columns & truth_columns <= tables.SHARED_COLUMNS


def test_interval_and_interval_truth_match_one_to_one(bench_result: RunResult) -> None:
    log, truth = bench_result.interval, bench_result.interval_truth
    assert len(log) == len(truth) == 8 * 150
    assert log[INTERVAL_KEY].equals(truth[INTERVAL_KEY])
    merged = log[INTERVAL_KEY].merge(truth[INTERVAL_KEY], on=INTERVAL_KEY, validate="one_to_one")
    assert len(merged) == len(log)
    assert set(log["hole_id"]) == set(bench_result.log["hole"]["hole_id"])
    assert set(log["run_id"]) == set(bench_result.log["tool_run"]["run_id"])
    assert set(bench_result.truth["tool_truth"]["run_id"]) == set(log["run_id"])
    assert set(log["config_id"]) == set(bench_result.log["rig_config"]["config_id"])


def test_validate_reports_problems() -> None:
    frame = pd.DataFrame(
        {
            "hole_id": ["H1", "H1", None],
            "version": ["plan", "plan", "plan"],
            "md_m": [0.0, 0.0, "deep"],
            "extra": [1, 2, 3],
        }
    )
    problems = tables.validate("survey", frame)
    text = "\n".join(problems)
    assert "required column 'theta_deg' is missing" in text
    assert "unknown column 'extra'" in text
    assert "survey.hole_id: 1 blank values" in text
    assert "survey.md_m: expected float" in text
    assert "1 rows repeat the key" in text


def test_conform_orders_columns_and_keeps_blanks() -> None:
    frame = pd.DataFrame(
        {
            "quality": [0],
            "p_rot_in": [1.0e7],
            "rop_m_s": [0.01],
            "hole_id": ["H1"],
            "p_feed_A": [5.0e6],
            "rod_count": [None],
            "run_id": [""],
        }
    )
    out = tables.conform("interval", frame)
    names = list(out.columns)
    assert names.index("new_length_m") < names.index("p_feed_A") < names.index("p_rot_in")
    assert names.index("p_rot_in") < names.index("rop_m_s") < names.index("quality")
    assert "wob_N" not in names and "state_main" not in names  # optional columns stay out
    assert pd.isna(out.loc[0, "rod_count"]) and out["rod_count"].dtype == "Int64"
    assert out.loc[0, "run_id"] is None
    assert np.isnan(out.loc[0, "t_valid_s"])
    with pytest.raises(ValueError, match="unknown columns"):
        tables.conform("interval", frame.assign(ucs_MPa=100.0))
    assert len(tables.empty("event")) == 0
    assert list(tables.empty("event").columns) == list(tables.EVENT.column_names)


# ------------------------------------------------------------------------ writer


def test_all_files_are_written(bench_result: RunResult, tmp_path: Path) -> None:
    paths = write_run(bench_result, tmp_path / "run", plots=False)
    expected = (
        LOG_FILES
        | TRUTH_FILES
        | {"log/rig_config/R1.yaml", "log/rig_config/R2.yaml", "scenario.yaml", "manifest.json"}
    )
    assert files_below(tmp_path / "run") == expected
    assert {p.relative_to(tmp_path / "run").as_posix() for p in paths.values()} == expected


def test_csv_columns(bench_result: RunResult, drift_result: RunResult, tmp_path: Path) -> None:
    write_example("bench", tmp_path / "bench")
    write_example("drift", tmp_path / "drift")
    bench = pd.read_csv(tmp_path / "bench" / "log" / "interval.csv")
    drift = pd.read_csv(tmp_path / "drift" / "log" / "interval.csv")
    head = [*INTERVAL_KEY, "config_id", "run_id", "rod_count", "e_m", "n_m", "u_m"]
    assert list(bench.columns[:12]) == [*head, "t_valid_s", "new_length_m"]
    assert list(bench.columns[12:19]) == [
        "p_feed_A", "rpm", "p_rot_in", "air_p", "p_feed_B", "p_rot_out", "rop_m_s",
    ]  # fmt: skip
    assert list(drift.columns[12:17]) == ["p_perc", "p_feed_A", "p_rot_in", "p_damp", "rop_m_s"]
    for frame in (bench, drift):
        assert list(frame.columns[-10:]) == list(q.QFRAC_COLUMNS)
        assert frame.columns[-11] == "quality"
    truth = pd.read_csv(tmp_path / "bench" / "truth" / "interval_truth.csv")
    assert list(truth.columns[:4]) == INTERVAL_KEY
    assert {"ucs_MPa", "wob_true_N", "rop_true_m_s", "se_true_MPa", "state_true"} <= set(truth)
    assert len(bench) == len(truth) == 8 * 150
    hole = pd.read_csv(tmp_path / "bench" / "log" / "hole.csv")
    assert list(hole.columns) == list(tables.HOLE.column_names)
    assert len(hole) == 8


def test_floats_have_six_significant_digits(bench_result: RunResult, tmp_path: Path) -> None:
    write_example("bench", tmp_path)
    text = (tmp_path / "log" / "interval.csv").read_text(encoding="utf-8")
    assert "\r" not in text
    lines = text.splitlines()
    index = lines[0].split(",").index("rop_m_s")
    for line in lines[1:200]:
        cell = line.split(",")[index]
        if cell:
            digits = cell.split("e")[0].replace(".", "").replace("-", "").lstrip("0")
            assert len(digits) <= 6
    written = pd.read_csv(tmp_path / "log" / "interval.csv")
    assert np.allclose(
        written["rop_m_s"], bench_result.interval["rop_m_s"], rtol=1e-5, equal_nan=True
    )


def test_dropouts_are_blank_cells(bench_raw: dict[str, Any], tmp_path: Path) -> None:
    bench_raw["effects"]["sensor_noise"] = {"enabled": True, "p_dropout": 0.05, "p_spike": 0.0}
    result = run_scenario(small_bench(bench_raw))
    write_run(result, tmp_path, plots=False)
    blank = result.interval["rpm"].isna()
    assert 20 < blank.sum() < 120
    lines = (tmp_path / "log" / "interval.csv").read_text(encoding="utf-8").splitlines()
    index = lines[0].split(",").index("rpm")
    cells = [line.split(",")[index] for line in lines[1:]]
    assert [cell == "" for cell in cells] == blank.tolist()
    assert "nan" not in "\n".join(lines).lower()
    faults = result.truth["event_truth"]
    dropped = faults[(faults["type"] == "sensor_fault") & (faults["channel"] == "rpm")]
    assert len(dropped) == blank.sum()
    assert "sensor_fault" not in set(result.log["event"]["type"])


def test_same_seed_gives_byte_identical_csv(bench_raw: dict[str, Any], tmp_path: Path) -> None:
    cfg = small_bench(bench_raw)
    write_run(run_scenario(cfg), tmp_path / "a", plots=False)
    write_run(run_scenario(cfg), tmp_path / "b", plots=False)
    names = sorted(files_below(tmp_path / "a") - {"manifest.json", "truth/geology.npz"})
    assert len(names) == 13
    for name in names:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name
    hashes = []
    for d in ("a", "b"):
        manifest = json.loads((tmp_path / d / "manifest.json").read_text(encoding="utf-8"))
        hashes.append({k: v["sha256"] for k, v in manifest["files"].items()})
    assert hashes[0] == hashes[1]
    write_run(run_scenario(cfg.with_seed(43)), tmp_path / "c", plots=False)
    for name in ("log/interval.csv", "truth/interval_truth.csv"):
        assert (tmp_path / "a" / name).read_bytes() != (tmp_path / "c" / name).read_bytes()


def test_geology_npz_contents(bench_result: RunResult, tmp_path: Path) -> None:
    write_example("bench", tmp_path)
    with np.load(tmp_path / "truth" / "geology.npz") as data:
        assert data["unit_id"].shape == (80, 50, 64)
        assert data["ucs_MPa"].shape == (80, 50, 64)
        assert np.allclose(data["ucs_MPa"], bench_result.grid.ucs_pa / 1e6, rtol=1e-6)
        assert data["is_void"].sum() == bench_result.grid.is_void.sum() > 0
        assert data["cell_m"].tolist() == [1.0, 1.0, 0.25]
        assert data["origin_m"].tolist() == [0.0, 0.0, 0.0]
        assert data["unit_names"].tolist() == ["soft", "medium", "hard"]


def test_scenario_yaml_reloads_to_the_same_scenario(
    bench_result: RunResult, tmp_path: Path
) -> None:
    write_example("bench", tmp_path)
    reloaded = load_scenario(tmp_path / "scenario.yaml")
    assert reloaded == bench_result.scenario
    text = (tmp_path / "scenario.yaml").read_text(encoding="utf-8")
    assert "wear_length_m" in text  # defaults are written out
    assert "schema_version: 2" in text


def test_manifest(bench_result: RunResult, tmp_path: Path) -> None:
    import hashlib

    write_example("bench", tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["contract_version"] == CONTRACT_VERSION == "1"
    assert manifest["seeds"] == {"geology": 42, "operation": 42, "sensor": 42}
    assert manifest["scenario"] == "bench_rotary"
    assert manifest["version"]
    assert manifest["created_utc"].endswith("+00:00")
    files = manifest["files"]
    assert set(files) == files_below(tmp_path) - {"manifest.json"}
    assert files["log/interval.csv"]["rows"] == 1200
    assert files["truth/interval_truth.csv"]["rows"] == 1200
    assert files["log/hole.csv"]["rows"] == 8
    assert "rows" not in files["truth/geology.npz"]
    for name, info in files.items():
        assert info["sha256"] == hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()


def test_rig_documents_split_nominal_and_actual(tmp_path: Path) -> None:
    raw = schema2_raw()
    raw["equipment"][0]["actual"] = {"feed": {"efficiency": 0.8}}
    raw["equipment"][0]["sensors"] = {"gain": {"p_feed_A": 1.03}}
    result = run_scenario(Scenario.model_validate(raw))
    write_run(result, tmp_path, plots=False)
    document = yaml.safe_load(
        (tmp_path / "log" / "rig_config" / "R1-A.yaml").read_text(encoding="utf-8")
    )
    truth = yaml.safe_load((tmp_path / "truth" / "rig_truth.yaml").read_text(encoding="utf-8"))
    assert document["profile"] == "DR410i_MRH10"
    assert document["nominal"]["feed"]["efficiency"] == 0.9
    assert truth["R1-A"]["actual"]["feed"]["efficiency"] == 0.8
    assert truth["R1-A"]["sensor_gain"]["p_feed_A"] == 1.03
    assert "wear" not in document["nominal"] and "wear" in truth["R1-A"]["actual"]
    assert "gain" not in json.dumps(document)
    assert "0.8" not in (tmp_path / "log" / "rig_config.csv").read_text(encoding="utf-8").split(
        "\n"
    )[1].split(",")
    channels = document["channels"]
    assert channels["p_feed_A"]["installed"] and channels["rpm"]["installed"]
    assert not channels["p_perc"]["installed"]
    assert document["provenance"]["feed.efficiency"]["assumed"] is True
    assert document["limits"]["torque_max_nm"] == {"value": 12000.0, "source": "scenario"}


def test_dth_hammer_table_is_truth_only(tmp_path: Path) -> None:
    raw = uniform_raw(rigs=[{**PERCUSSIVE_RIG, "hammer": "dth", "bit_diameter_mm": 115}])
    result = run_scenario(Scenario.model_validate(raw))
    write_run(result, tmp_path, plots=False)
    document = yaml.safe_load(
        (tmp_path / "log" / "rig_config" / "J1.yaml").read_text(encoding="utf-8")
    )
    truth = yaml.safe_load((tmp_path / "truth" / "rig_truth.yaml").read_text(encoding="utf-8"))
    assert document["method"] == "DTH"
    assert document["nominal"]["impact"] is None
    assert truth["J1"]["actual"]["impact"] is not None


# ------------------------------------------------------------------------ reader


@pytest.mark.parametrize("name", ["bench", "drift"])
def test_reader_round_trip(
    name: str, bench_result: RunResult, drift_result: RunResult, tmp_path: Path
) -> None:
    result = bench_result if name == "bench" else drift_result
    write_run(result, tmp_path, plots=False)
    data = read_run(tmp_path)
    assert data.name == result.name
    assert set(data.log) == set(result.log) and set(data.truth) == set(result.truth)
    for written, read in ((result.log, data.log), (result.truth, data.truth)):
        for table, frame in written.items():
            expected = tables.conform(table, frame)
            assert tables.validate(table, read[table]) == []
            pd.testing.assert_frame_equal(read[table], expected, check_exact=False, rtol=1e-5)
    assert data.grid is not None and data.grid.shape == result.grid.shape
    assert np.array_equal(data.grid.unit_id, result.grid.unit_id)
    assert np.allclose(data.grid.ucs_pa, result.grid.ucs_pa, rtol=1e-6)
    assert data.manifest["contract_version"] == "1"
    assert set(data.rig_documents) == {rig.config_id for rig in result.rig_configs}


def test_reader_accepts_the_log_directory_and_a_run_without_truth(
    bench_result: RunResult, tmp_path: Path
) -> None:
    import shutil

    write_example("bench", tmp_path / "run")
    shutil.copytree(tmp_path / "run" / "log", tmp_path / "site" / "log")
    for root in (tmp_path / "site", tmp_path / "site" / "log"):
        data = read_run(root)
        assert data.name == "site"
        assert len(data.log["interval"]) == 1200
        assert data.truth == {} and data.grid is None and data.manifest == {}
    with pytest.raises(FileNotFoundError, match="no log/ directory"):
        read_run(tmp_path / "missing")


def test_read_table_keeps_unknown_columns(tmp_path: Path) -> None:
    frame = pd.DataFrame(
        {"hole_id": ["H1"], "version": ["plan"], "md_m": [0.0], "note": ["x"], "sigma_deg": [None]}
    )
    frame.to_csv(tmp_path / "survey.csv", index=False)
    read = read_table("survey", tmp_path / "survey.csv")
    assert read.loc[0, "note"] == "x"
    assert np.isnan(read.loc[0, "sigma_deg"])
    assert "unknown column 'note'" in "\n".join(tables.validate("survey", read))
    path = write_table("survey", read.drop(columns="note"), tmp_path)
    assert path == tmp_path / "log" / "survey.csv"
    assert tables.validate("survey", read_table("survey", path)) == []


# -------------------------------------------------- calibration, nominal and actual


def test_derived_channels_are_blank_without_calibration() -> None:
    raw = schema2_raw()
    raw["equipment"][0]["sensors"] = {"calib_wob": False, "calib_torque": False}
    result = run_scenario(Scenario.model_validate(raw))
    log = result.interval
    for name in (*DERIVED_CHANNELS, *WORK_COLUMNS):
        assert log[name].isna().all(), name
    assert log["rop_m_s"].notna().all() and log["p_feed_A"].notna().all()
    assert (log["volume_new_m3"] > 0).all()
    assert (log["quality"] & int(q.QualityBit.CALIBRATION_MISSING) != 0).all()
    assert (log["qfrac_calibration_missing"] == 1.0).all()
    # The true values do not depend on what the logger can convert.
    assert result.interval_truth["wob_true_N"].notna().all()
    assert not result.log["rig_config"]["calib_wob"].any()


def test_one_missing_calibration_blanks_only_its_channels() -> None:
    raw = schema2_raw()
    raw["equipment"][0]["sensors"] = {"calib_torque": False}
    log = run_scenario(Scenario.model_validate(raw)).interval
    assert log["wob_N"].notna().all() and log["work_axial_J"].notna().all()
    assert log["torque_bit_Nm"].isna().all() and log["work_rot_J"].isna().all()
    assert log["se_MPa"].isna().all()
    assert (log["quality"] & int(q.QualityBit.CALIBRATION_MISSING) != 0).all()


def test_nominal_and_actual_dimensions_separate_derived_and_true_wob() -> None:
    def run(actual_efficiency: float | None, includes_weight: bool) -> RunResult:
        raw = schema2_raw()
        entry = raw["equipment"][0]
        entry["assumed"] = {"feed": {"includes_weight": includes_weight}}
        if actual_efficiency is not None:
            entry["actual"] = {"feed": {"efficiency": actual_efficiency}}
        return run_scenario(Scenario.model_validate(raw))

    same = run(None, True)
    assert same.interval_truth["wob_true_N"].to_numpy() == pytest.approx(
        same.interval["wob_N"].to_numpy(), rel=1e-12
    )
    # Nominal efficiency 0.9, actual 0.8: the logger converts the pressures with 0.9,
    # the bit sees 8/9 of that force (eqs. A1, A2).
    worn = run(0.8, True)
    ratio = worn.interval_truth["wob_true_N"] / worn.interval["wob_N"]
    assert ratio.to_numpy() == pytest.approx(0.8 / 0.9, rel=1e-9)
    assert worn.interval["wob_N"].to_numpy() == pytest.approx(140e3, rel=1e-9)
    assert worn.interval["p_feed_A"].equals(same.interval["p_feed_A"])
    # With the string weight in eq. A3 only the cylinder part of the force scales.
    free = run(0.8, False)
    weight = free.interval["wob_N"] - 140e3
    assert (weight > 0).all() and weight.is_monotonic_increasing
    assert free.interval_truth["wob_true_N"].to_numpy() == pytest.approx(
        (140e3 * 0.8 / 0.9 + weight).to_numpy(), rel=1e-9
    )
    # A weaker true force drills slower in truth and in the measured rate alike.
    assert (worn.interval["rop_m_s"] < same.interval["rop_m_s"]).all()


def test_actual_sensor_gain_shifts_the_measured_channel_only() -> None:
    raw = schema2_raw()
    plain = run_scenario(Scenario.model_validate(raw))
    raw["equipment"][0]["sensors"] = {"gain": {"p_feed_A": 1.05}}
    biased = run_scenario(Scenario.model_validate(raw))
    assert biased.interval["p_feed_A"].to_numpy() == pytest.approx(
        1.05 * plain.interval["p_feed_A"].to_numpy(), rel=1e-12
    )
    assert (biased.interval["wob_N"] > plain.interval["wob_N"]).all()
    assert biased.interval_truth["wob_true_N"].equals(plain.interval_truth["wob_true_N"])
    assert biased.interval["rop_m_s"].equals(plain.interval["rop_m_s"])


# ------------------------------------------------------------------------ labels


def label_raw(**spec: Any) -> dict[str, Any]:
    raw = schema2_raw()
    raw["labels"] = [{"method": "ucs_lab", "spacing_m": 1.0, "error_cv": 0.0, **spec}]
    return raw


def test_labels_follow_the_rock_field(tmp_path: Path) -> None:
    result = run_scenario(Scenario.model_validate(label_raw()))
    label = result.log["label"]
    assert tables.validate("label", tables.conform("label", label)) == []
    assert len(label) == 15
    assert label["label_id"].is_unique and label["label_id"].iloc[0] == "L1-H001-001"
    assert (label["method"] == "ucs_lab").all() and (label["unit"] == "MPa").all()
    assert label["value"].to_numpy() == pytest.approx(100.0)
    assert (label["to_md_m"] - label["from_md_m"]).to_numpy() == pytest.approx(0.15)
    assert label["from_md_m"].iloc[0] == pytest.approx(0.5 - 0.075)
    assert label["u_m"].to_numpy() == pytest.approx(20.0 - (0.5 + np.arange(15)))
    assert (label["sigma"] == 0.0).all()
    paths = write_run(result, tmp_path, plots=False)
    assert paths["label"] == tmp_path / "log" / "label.csv"
    assert len(read_run(tmp_path).log["label"]) == 15


def test_label_error_and_point_load() -> None:
    raw = label_raw(error_cv=0.1)
    raw["labels"].append({"method": "point_load", "spacing_m": 3.0, "error_cv": 0.0})
    result = run_scenario(Scenario.model_validate(raw))
    label = result.log["label"]
    ucs = label[label["method"] == "ucs_lab"]
    assert 0.03 < np.log(ucs["value"] / 100.0).std() < 0.25
    assert ucs["sigma"].to_numpy() == pytest.approx(0.1 * ucs["value"].to_numpy())
    point = label[label["method"] == "point_load"]
    assert len(point) == 5
    assert point["value"].to_numpy() == pytest.approx(100.0 / 24.0)
    assert point["label_id"].str.startswith("L2-").all()
    again = run_scenario(Scenario.model_validate(raw)).log["label"]
    pd.testing.assert_frame_equal(label, again)
    # The labels do not change the drilling log.
    plain = run_scenario(Scenario.model_validate(schema2_raw()))
    assert plain.interval.equals(result.interval)
    assert "label" not in plain.log


def test_no_specimen_is_recovered_from_fractured_rock_or_voids() -> None:
    raw = label_raw(no_recovery_fracture_index=0.5)
    raw["geology"]["features"] = [
        {
            "type": "fracture_zone",
            "point_m": [10.5, 10.5, 14.0],
            "strike_deg": 0,
            "dip_deg": 0,
            "thickness_m": 2.0,
            "fracture_index": 0.8,
        },
        {"type": "void", "center_m": [10.5, 10.5, 8.5], "radii_m": [3, 3, 1.0]},
    ]
    result = run_scenario(Scenario.model_validate(raw))
    label = result.log["label"]
    depth = (label["from_md_m"] + label["to_md_m"]) / 2.0
    assert 8 <= len(label) < 15
    assert not ((depth > 5.2) & (depth < 6.8)).any()  # fracture zone at 5 to 7 m
    assert not ((depth > 10.7) & (depth < 12.3)).any()  # void at 10.5 to 12.5 m
    assert (depth < 4.8).sum() == 5


def test_labels_on_every_second_hole(bench_raw: dict[str, Any]) -> None:
    cfg = small_bench(bench_raw)  # schema 1 has no labels: add them after conversion
    cfg = cfg.model_copy(update={"labels": [LabelSpec(hole_every=2, spacing_m=5.0)]})
    label = run_scenario(cfg).log["label"]
    assert set(label["hole_id"]) <= {"H001", "H003", "H005", "H007"}
    assert label.groupby("hole_id").size().max() <= 3


# ----------------------------------------------------------------------- quality


def interval_frame(**columns: Any) -> pd.DataFrame:
    n = 8
    base: dict[str, Any] = {
        "hole_id": ["H1"] * 5 + ["H2"] * 3,
        "config_id": "C1",
        "from_md_m": np.r_[np.arange(5), np.arange(3)] * 0.1,
        "to_md_m": (np.r_[np.arange(5), np.arange(3)] + 1) * 0.1,
        "new_length_m": 0.1,
        "e_m": 0.0,
        "n_m": 0.0,
        "u_m": 0.0,
        "rpm": np.full(n, 90.0),
    }
    base.update(columns)
    return pd.DataFrame(base)


def test_quality_bits_come_from_the_table() -> None:
    assert int(q.QualityBit.NON_DRILLING) == 4
    assert int(q.QualityBit.CONTROL_INTERVENTION) == 32
    assert sorted(q.BIT_NAMES) == [2**i for i in range(12)]
    assert set(q.LOGGER_BITS) | set(q.CONSUMER_BITS) == set(q.BIT_NAMES)
    assert set(q.CHECKABLE_BITS) <= set(q.LOGGER_BITS)
    assert q.qfrac_column(256) == "qfrac_long_gap"
    assert len(q.QFRAC_COLUMNS) == len(q.LOGGER_BITS) == 10


def test_long_runs_do_not_cross_groups() -> None:
    flags = np.array([1, 1, 0, 1, 1, 1, 1, 1], dtype=bool)
    groups = np.array(["a"] * 5 + ["b"] * 3)
    assert q.long_runs(flags, groups, 3).tolist() == [False] * 5 + [True] * 3
    assert q.long_runs(flags, np.array(["a"] * 8), 3).tolist() == [False] * 3 + [True] * 5
    assert q.long_runs(np.array([], dtype=bool), np.array([]), 3).tolist() == []


def test_non_drilling_fraction() -> None:
    frame = interval_frame(new_length_m=[0.1, 0.05, 0.0, np.nan, 0.1, 0.1, 0.1, 0.1 - 1e-12])
    assert q.non_drilling_fraction(frame) == pytest.approx([0, 0.5, 1, 1, 0, 0, 0, 0])


def test_saturated_uses_the_range_of_each_configuration() -> None:
    frame = interval_frame(rpm=[90, 200, 250, np.nan, 90, 90, 200, 90])
    frame.loc[5:, "config_id"] = "C2"
    ranges = {"C1": {"rpm": (0.0, 200.0), "p_perc": (0.0, 1.0)}, "C2": {"rpm": (0.0, 300.0)}}
    assert q.saturated(frame, ranges).tolist() == [False, True, True] + [False] * 5


def test_long_gap_needs_three_blank_intervals_of_a_recorded_channel() -> None:
    frame = interval_frame(
        rpm=[np.nan, np.nan, 90, np.nan, np.nan, np.nan, np.nan, np.nan],
        p_perc=np.nan,  # never recorded by this configuration: not a gap
    )
    assert q.long_gap(frame, ["rpm", "p_perc", "p_damp"]).tolist() == [False] * 5 + [True] * 3
    assert not q.long_gap(frame.iloc[:5], ["rpm"]).any()


def test_position_uncertain() -> None:
    frame = interval_frame()
    frame.loc[1, "u_m"] = np.nan
    assert q.position_uncertain(frame, {"H1"}).tolist() == [False, True] + [False] * 3 + [True] * 3


def test_combine_sets_a_bit_where_its_fraction_is_positive() -> None:
    quality = q.combine({4: np.array([0.0, 0.5, 1.0]), 32: np.array([0.2, 0.0, 1.0])}, 3)
    assert quality.tolist() == [32, 4, 36]


def test_quality_of_a_run(bench_result: RunResult) -> None:
    log = bench_result.interval
    assert log["quality"].dtype.kind == "i" and (log["quality"] >= 0).all()
    assert not (log["quality"] & sum(q.CONSUMER_BITS)).any()  # consumer bits are not set here
    for bit in q.LOGGER_BITS:
        fraction = log[q.qfrac_column(bit)]
        assert fraction.between(0.0, 1.0).all()
        assert ((log["quality"] & bit) != 0).tolist() == (fraction > 0).tolist()
    assert (log["quality"] == 0).mean() > 0.9  # a plain run is mostly clean


def test_long_dropout_sets_the_gap_bit(bench_raw: dict[str, Any]) -> None:
    bench_raw["effects"]["sensor_noise"] = {"enabled": True, "p_dropout": 0.4, "p_spike": 0.0}
    log = run_scenario(small_bench(bench_raw)).interval
    gap = (log["quality"] & int(q.QualityBit.LONG_GAP)) != 0
    assert 0 < gap.sum() < len(log)
    measured = [c for c in MEASURED_ORDER if c in log.columns]
    assert log.loc[gap, measured].isna().any(axis=1).all()


# ------------------------------------------------------------------------- plots


@pytest.mark.parametrize("name", ["bench", "drift"])
def test_plots_are_written(
    name: str, bench_raw: dict[str, Any], drift_raw: dict[str, Any], tmp_path: Path
) -> None:
    cfg = small_bench(bench_raw) if name == "bench" else small_drift(drift_raw)
    result = run_scenario(cfg.model_copy(update={"output": cfg.output.model_copy(
        update={"max_hole_logs": 2}
    )}))  # fmt: skip
    paths = write_run(result, tmp_path)
    plots = sorted(p.name for p in (tmp_path / "plots").iterdir())
    last = result.holes[-1].hole_id
    assert plots == ["hole_H001.png", f"hole_{last}.png", "plan.png", "section.png"]
    assert all((tmp_path / "plots" / p).stat().st_size > 5000 for p in plots)
    assert paths["plots/section.png"] == tmp_path / "plots" / "section.png"
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert "plots/section.png" in manifest["files"]


def test_plots_follow_scenario_setting_and_override(tmp_path: Path) -> None:
    result = run_scenario(Scenario.model_validate(uniform_raw()))  # output.plots: false
    assert not any(name.startswith("plots/") for name in write_run(result, tmp_path / "off"))
    assert not (tmp_path / "off" / "plots").exists()
    write_run(result, tmp_path / "on", plots=True)
    assert (tmp_path / "on" / "plots" / "section.png").exists()


def test_plots_from_a_run_directory_with_and_without_truth(
    bench_result: RunResult, tmp_path: Path
) -> None:
    import shutil

    write_example("bench", tmp_path / "run")
    full = write_plots(read_run(tmp_path / "run"), tmp_path / "full", max_hole_logs=1)
    assert [p.name for p in full] == ["section.png", "plan.png", "hole_H001.png"]
    shutil.copytree(tmp_path / "run" / "log", tmp_path / "site" / "log")
    measured = write_plots(read_run(tmp_path / "site"), tmp_path / "measured", max_hole_logs=1)
    assert [p.name for p in measured] == ["plan.png", "hole_H001.png"]  # no section
    assert all(p.stat().st_size > 5000 for p in full + measured)


def test_select_hole_ids(bench_result: RunResult) -> None:
    assert select_hole_ids(bench_result, 0) == []
    assert select_hole_ids(bench_result, 3) == ["H001", "H005", "H008"]
    assert len(select_hole_ids(bench_result, 50)) == 8


def test_hole_table(bench_result: RunResult) -> None:
    hole = bench_result.log["hole"]
    assert hole["config_id"].tolist() == ["R1", "R1", "R2", "R2"] * 2
    assert (hole["plan_length_m"] == 15.0).all()
    assert (hole["plan_theta_deg"] == 0.0).all()
    assert (hole["end_reason"] == "planned_depth").all()
    assert (hole["t_end_s"] > hole["t_start_s"]).all()
    assert hole["order"].tolist() == [0, 1, 0, 1, 2, 3, 2, 3]
    survey = bench_result.log["survey"]
    assert len(survey) == 16 and (survey["version"] == "plan").all()
    toe = survey[survey["md_m"] > 0]
    assert (toe["u_m"].to_numpy() == hole["plan_u_m"].to_numpy() - 15.0).all()
