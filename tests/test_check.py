"""Tests for the checker (``contract/check.py``, ``mwd-sim check``)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from mwd_sim.cli import app
from mwd_sim.config import Scenario
from mwd_sim.contract import tables
from mwd_sim.contract.check import (
    CheckReport,
    _interval_rows,
    check_log,
    check_run,
    sensor_ranges,
    write_quality,
)
from mwd_sim.contract.reader import RunData, read_run
from mwd_sim.contract.writer import write_run, write_table
from mwd_sim.engine.quasi_static import run_scenario
from mwd_sim.measurement import quality as q

from .conftest import small_scenario, write_example

runner = CliRunner()
CHECKABLE = sum(q.CHECKABLE_BITS)


def small_bench(raw: dict[str, Any]) -> Scenario:
    return small_scenario("bench", raw)


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    return write_example("bench", tmp_path / "run")


@pytest.fixture
def data(run_dir: Path) -> RunData:
    return read_run(run_dir)


def recheck(data: RunData, **changed: pd.DataFrame) -> CheckReport:
    return check_log({**data.log, **changed}, data.rig_documents)


def holes_of(report: CheckReport, check: str) -> set[str]:
    return {f.hole_id for f in report.findings if f.check == check and f.hole_id is not None}


def bit_set(report: CheckReport, bit: int) -> np.ndarray:
    assert report.quality is not None
    return (report.quality["quality"].to_numpy() & bit) != 0


# -------------------------------------------------------------- simulator output


@pytest.mark.parametrize("name", ["bench", "drift"])
def test_simulator_output_passes(
    name: str, bench_raw: dict[str, Any], drift_raw: dict[str, Any], tmp_path: Path
) -> None:
    if name == "bench":
        cfg = small_bench(bench_raw)
    else:
        drift_raw["pattern"].update({"n_horizontal": 3, "n_vertical": 2})
        cfg = Scenario.model_validate(drift_raw)
    result = run_scenario(cfg)
    write_run(result, tmp_path, plots=False)
    data, report = check_run(tmp_path)
    assert report.ok and report.errors == ()
    assert {f.check for f in report.findings} <= {"range", "long_gap"}  # warnings only
    assert report.rows["interval"] == len(result.interval)
    # The logger and the checker agree on every bit that the measured data decide.
    assert report.quality_changed == 0
    assert report.quality is not None
    stored = data.log["interval"]
    assert report.quality["quality"].tolist() == stored["quality"].tolist()
    for column in q.QFRAC_COLUMNS:
        assert report.quality[column].to_numpy() == pytest.approx(stored[column].to_numpy())
    assert set(report.bit_counts) == set(q.CHECKABLE_BITS)
    assert report.bit_counts[1] == report.bit_counts[2] == report.bit_counts[8] == (0, 0)
    assert report.bit_counts[1024] == (0, 0)


def test_report_text_and_tables(data: RunData) -> None:
    assert sensor_ranges(data.rig_documents)["R1"]["rpm"][1] > 0
    report = recheck(data)
    text = report.format()
    assert "result: 0 error(s)" in text and "position_uncertain" in text
    summary = report.summary()
    assert list(summary.columns) == ["check", "severity", "table", "count", "holes", "message"]
    assert summary["count"].sum() == sum(f.count for f in report.findings)
    by_hole = report.by_hole()
    assert by_hole.to_numpy().sum() == summary["count"].sum()
    assert set(by_hole.index) == holes_of(report, "range") | holes_of(report, "long_gap")


def test_cli_check_exit_codes(run_dir: Path) -> None:
    result = runner.invoke(app, ["check", str(run_dir)])
    assert result.exit_code == 0, result.output
    assert "tables: rig_config 2, hole 8" in result.output
    assert "quality column: 0 rows differ" in result.output
    assert runner.invoke(app, ["check", str(run_dir / "log")]).exit_code == 0
    (run_dir / "log" / "hole.csv").unlink()
    broken = runner.invoke(app, ["check", str(run_dir)])
    assert broken.exit_code == 1
    assert "required table 'hole' is missing" in broken.output
    assert runner.invoke(app, ["check", str(run_dir / "truth")]).exit_code == 1  # no log/


# ------------------------------------------------------------------ each problem


def test_duplicate_rows_are_reported(data: RunData) -> None:
    interval = data.log["interval"]
    own = interval[interval["hole_id"] == "H003"]
    doubled = pd.concat([interval, own.iloc[10:13]], ignore_index=True)
    report = recheck(data, interval=doubled)
    assert not report.ok
    assert report.count("duplicate") == 3
    assert holes_of(report, "duplicate") == {"H003"}
    # A repeated key is not also counted as a depth problem.
    assert report.count("depth_jump") == 0 and report.count("sequence_gap") == 0


def test_clock_reset_is_reported(data: RunData) -> None:
    hole = data.log["hole"].copy()
    second = hole.index[hole["hole_id"] == "H002"][0]  # second hole of R1
    hole.loc[second, ["t_start_s", "t_end_s"]] = [10.0, 500.0]
    report = recheck(data, hole=hole)
    assert not report.ok
    assert holes_of(report, "clock_reset") >= {"H002"}
    interval = data.log["interval"]
    flagged = bit_set(report, int(q.QualityBit.TIME_ERROR))
    assert flagged[(interval["hole_id"] == "H002").to_numpy()].all()
    assert not flagged[(interval["hole_id"] == "H001").to_numpy()].any()
    assert report.bit_counts[1][1] >= 1

    event = data.log["event"].copy()
    rows = event.index[event["hole_id"] == "H004"]
    event.loc[rows[-1], "t_start_s"] = event.loc[rows[0], "t_start_s"] - 5.0
    event.loc[rows[-1], "t_end_s"] = event.loc[rows[-1], "t_start_s"]
    report = recheck(data, event=event)
    assert holes_of(report, "clock_reset") == {"H004"}
    assert {f.table for f in report.findings if f.check == "clock_reset"} == {"event"}


def test_missing_intervals_are_reported(data: RunData) -> None:
    interval = data.log["interval"]
    rows = interval.index[interval["hole_id"] == "H005"]
    report = recheck(data, interval=interval.drop(rows[20:24]).reset_index(drop=True))
    assert not report.ok
    assert report.count("sequence_gap") == 1
    assert holes_of(report, "sequence_gap") == {"H005"}
    assert report.count("depth_jump") == 0

    event = data.log["event"]
    report = recheck(data, event=event.drop(event.index[3:5]).reset_index(drop=True))
    gaps = [f for f in report.findings if f.check == "sequence_gap"]
    assert [(f.table, f.count) for f in gaps] == [("event", 2)]


def test_pressure_in_the_wrong_unit_is_reported(data: RunData) -> None:
    interval = data.log["interval"].copy()
    interval["p_feed_A"] = interval["p_feed_A"] / 1.0e5  # bar written into a Pa column
    report = recheck(data, interval=interval)
    assert not report.ok
    unit = [f for f in report.findings if f.check == "unit"]
    assert len(unit) == 8 and all("p_feed_A" in f.message for f in unit)
    assert holes_of(report, "unit") == set(interval["hole_id"])

    rate = data.log["interval"].copy()
    own = rate["hole_id"] == "H002"
    rate.loc[own, "rop_m_s"] = rate.loc[own, "rop_m_s"] * 60.0 * 60.0  # far above 30 m/min
    report = recheck(data, interval=rate)
    assert holes_of(report, "unit") == {"H002"}
    assert "rop_m_s" in report.summary().query("check == 'unit'")["message"].iloc[0]


def test_depth_jump_is_reported(data: RunData) -> None:
    interval = data.log["interval"].copy()
    row = interval.index[interval["hole_id"] == "H006"][30]
    interval.loc[row, ["from_md_m", "to_md_m"]] -= 0.05  # overlaps the row before
    report = recheck(data, interval=interval)
    assert holes_of(report, "depth_jump") == {"H006"}
    assert report.count("depth_jump") == 1 and report.count("sequence_gap") == 1  # and back
    flagged = bit_set(report, int(q.QualityBit.DEPTH_ERROR))
    assert flagged.sum() == 1 and flagged[row]
    assert report.quality_changed == 1

    interval = data.log["interval"].copy()
    interval.loc[row, "to_md_m"] = interval.loc[row, "from_md_m"]
    report = recheck(data, interval=interval)
    assert report.count("depth_jump") == 1


def test_long_blank_run_is_a_warning(data: RunData) -> None:
    interval = data.log["interval"].copy()
    rows = interval.index[interval["hole_id"] == "H007"][40:45]
    interval.loc[rows, "rpm"] = np.nan
    report = recheck(data, interval=interval)
    assert report.ok
    assert holes_of(report, "long_gap") == {"H007"}
    assert report.count("long_gap") == 5
    flagged = bit_set(report, int(q.QualityBit.LONG_GAP))
    assert np.flatnonzero(flagged).tolist() == rows.tolist()


def test_reentry_bit(data: RunData) -> None:
    interval = data.log["interval"]
    again = interval[interval["hole_id"] == "H001"].iloc[20:30].assign(pass_id=2)
    report = recheck(data, interval=pd.concat([interval, again], ignore_index=True))
    flagged = bit_set(report, int(q.QualityBit.REENTRY))
    assert flagged.sum() == 10 and flagged[-10:].all()
    assert report.bit_counts[8] == (10, 1)
    assert report.count("depth_jump") == 0  # a new pass is not a jump


def test_flagged_samples_mark_the_intervals_they_cover() -> None:
    """The rule of the logger: a sample covers the depth from the bottom of the sample
    before it to its own. One that ends on a boundary does not reach the next interval."""
    interval = pd.DataFrame(
        {
            "hole_id": "H001",
            "pass_id": 1,
            "from_md_m": [0.0, 0.1, 0.2, 0.3],
            "to_md_m": [0.1, 0.2, 0.3, 0.4],
        }
    )
    bottoms = [0.04, 0.10, 0.12, 0.31, 0.36, 0.40]
    sample = pd.DataFrame({"hole_id": "H001", "pass_id": 1, "bottom_m": bottoms})

    def rows(*flagged: int) -> list[int]:
        flags = np.zeros(len(sample), dtype=bool)
        flags[list(flagged)] = True
        return np.flatnonzero(_interval_rows(interval, sample, flags)).tolist()

    assert rows() == []
    assert rows(0) == [0]  # the first sample of a pass, by its own depth
    assert rows(1) == [0]  # ends on the boundary at 0.1 m
    assert rows(2) == [1]  # starts on that boundary
    assert rows(3) == [1, 2, 3]  # moves through a whole interval
    assert rows(5) == [3]  # the end of the pass
    other = sample.assign(pass_id=2)
    assert not _interval_rows(interval, other, np.ones(len(other), dtype=bool)).any()


def test_references_schema_and_ranges(data: RunData) -> None:
    interval = data.log["interval"].copy()
    interval.loc[interval["hole_id"] == "H008", "hole_id"] = "H999"
    report = recheck(data, interval=interval)
    assert holes_of(report, "reference") == {"H999"}
    assert report.count("reference") == 150

    odd = data.log["interval"].assign(ucs_MPa=100.0).drop(columns="quality")
    report = recheck(data, interval=odd)
    messages = [f.message for f in report.findings if f.check == "schema"]
    assert any("unknown column 'ucs_MPa'" in m for m in messages)
    assert any("required column 'quality' is missing" in m for m in messages)

    survey = data.log["survey"].copy()
    survey.loc[0, "az_deg"] = 400.0
    survey.loc[1, "theta_deg"] = 180.0  # allowed: straight up
    interval = data.log["interval"].copy()
    interval.loc[5, "new_length_m"] = 0.5
    interval.loc[6, "missing_frac"] = 1.5
    report = recheck(data, survey=survey, interval=interval)
    errors = [f for f in report.errors if f.check == "range"]
    assert sorted(f.table for f in errors) == ["interval", "interval", "survey"]
    assert all(f.hole_id == "H001" for f in errors)


def test_values_outside_the_sensor_range_are_warnings(data: RunData) -> None:
    interval = data.log["interval"].copy()
    top = sensor_ranges(data.rig_documents)["R1"]["rpm"][1]
    clean = recheck(data)
    interval.loc[3, "rpm"] = 2.0 * top
    interval.loc[4, "rpm"] = -1.0
    report = recheck(data, interval=interval)
    assert report.ok
    assert report.count("range") == clean.count("range") + 2
    saturated = bit_set(report, int(q.QualityBit.SATURATED))
    assert saturated[3] and not saturated[4]
    # Without the configuration documents saturation cannot be decided: the stored
    # bits stay.
    blind = check_log({**data.log, "interval": interval}, {})
    assert 16 in blind.bit_counts and blind.bit_counts[16] == (0, 0)
    assert bit_set(blind, 16).tolist() == ((data.log["interval"]["quality"] & 16) != 0).tolist()


def test_a_blank_in_an_integer_column_is_a_blank_for_the_checks(tmp_path: Path) -> None:
    """The integer columns are nullable. Their blanks are NaN for the checks with every
    supported pandas (before 2.2 the conversion raises without ``na_value``), also
    where a configuration document gives such a column a range."""
    data = read_run(write_example("bench_rotary_time", tmp_path / "run"))
    clean = check_log(data.log, data.rig_documents)
    assert clean.errors == ()

    documents = copy.deepcopy(data.rig_documents)
    for document in documents.values():
        document["channels"]["rod_count"] = {"range": [0.0, 1.0]}
    interval, sample = data.log["interval"].copy(), data.log["sample"].copy()
    assert (interval["rod_count"] > 1).any() and (sample["rod_count"] > 1).any()
    second = interval.index[interval["rod_count"] > 1]
    interval.loc[second[:3], "rod_count"] = pd.NA
    sample.loc[sample.index[sample["rod_count"] > 1][:3], "rod_count"] = pd.NA
    sample.loc[[5, 6], "seq"] = pd.NA
    report = check_log({**data.log, "interval": interval, "sample": sample}, documents)

    # A blank is not outside a range and not at the top of one.
    outside = int((interval["rod_count"] > 1).sum())
    assert report.count("range") == clean.count("range") + outside
    saturated = q.saturated(interval, sensor_ranges(documents))
    assert saturated[interval["rod_count"].notna()].all()
    assert not saturated[second[:3]].any()
    # A blank sequence number is no gap and no repeat.
    assert report.count("sequence_gap") == 0 and report.count("duplicate") == 0


# ------------------------------------------------------------------------- write


def test_write_restores_the_checkable_bits(run_dir: Path) -> None:
    original = read_run(run_dir).log["interval"]
    assert (original["quality"] & CHECKABLE).any()
    wiped = original.copy()
    wiped["quality"] = wiped["quality"] & ~CHECKABLE
    wiped["qfrac_saturated"] = 0.0
    write_table("interval", wiped, run_dir)

    data, report = check_run(run_dir)
    n_changed = int(((original["quality"] & CHECKABLE) != 0).sum())
    assert report.ok and report.quality_changed == n_changed > 0
    before = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))["files"][
        "log/interval.csv"
    ]
    path = write_quality(data, report)
    assert path == run_dir / "log" / "interval.csv"
    restored = read_run(run_dir).log["interval"]
    pd.testing.assert_frame_equal(restored, original)
    after = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))["files"][
        "log/interval.csv"
    ]
    assert after["rows"] == before["rows"] and after["sha256"] == before["sha256"]
    assert check_run(run_dir)[1].quality_changed == 0


def test_cli_write(run_dir: Path) -> None:
    interval = read_run(run_dir).log["interval"]
    rows = interval.index[interval["hole_id"] == "H002"][10:14]
    interval.loc[rows, "p_feed_A"] = np.nan
    write_table("interval", interval, run_dir)
    result = runner.invoke(app, ["check", str(run_dir)])
    assert result.exit_code == 0
    assert "quality column: 4 rows differ from the stored word (update with --write)" in (
        result.output
    )
    assert "long_gap" in result.output
    written = runner.invoke(app, ["check", str(run_dir), "--write"])
    assert written.exit_code == 0 and "4 rows changed" in written.output
    updated = read_run(run_dir).log["interval"]
    assert ((updated.loc[rows, "quality"] & 256) != 0).all()
    assert (updated.loc[rows, "qfrac_long_gap"] == 1.0).all()
    assert tables.validate("interval", updated) == []
    assert "quality column: 0 rows differ" in runner.invoke(app, ["check", str(run_dir)]).output
