"""Time samples to depth intervals (eq. L1) and the checks of a time log."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from mwd_sim.config import Scenario
from mwd_sim.contract import tables
from mwd_sim.contract.check import check_log
from mwd_sim.contract.reader import read_table
from mwd_sim.contract.writer import write_table
from mwd_sim.measurement import quality as q
from mwd_sim.measurement.logger import (
    DepthAggregator,
    DepthTracker,
    depth_jump_flags,
    depth_step_limit_m,
)

from .conftest import KIT_TOP_HAMMER, kit_raw

NAN = float("nan")


def aggregate(samples: list[dict[str, Any]], interval_m: float = 0.10, length_m: float = 1.0):
    logger = DepthAggregator(interval_m, length_m, n_channels=1, n_work=1, bits=(2, 16))
    for sample in samples:
        logger.add(**{"pass_id": 1, "values": (1.0,), **sample})
    logger.close()
    return logger.rows


def test_l1_reference_rate() -> None:
    """docs/PHYSICS.md §13: 5 cm in 1 s and 5 cm in 4 s make 0.02 m/s over the interval;
    a stop of 5 s halves the rate over all the time and leaves the valid time alone."""
    drilled = [
        {"period_s": 1.0, "start_m": 0.00, "end_m": 0.05, "drilling": True},
        {"period_s": 4.0, "start_m": 0.05, "end_m": 0.10, "drilling": True},
    ]
    (row,) = aggregate(drilled)
    assert row.new_length_m == pytest.approx(0.10)
    assert row.new_length_m / row.t_valid_s == pytest.approx(0.02)
    assert row.t_total_s == pytest.approx(5.0)

    stop = {"period_s": 5.0, "start_m": 0.05, "end_m": 0.05, "drilling": False}
    (row,) = aggregate([drilled[0], stop, drilled[1]])
    assert row.t_valid_s == pytest.approx(5.0)
    assert row.t_total_s == pytest.approx(10.0)
    assert row.new_length_m / row.t_total_s == pytest.approx(0.01)
    assert row.new_length_m / row.t_valid_s == pytest.approx(0.02)


def test_a_sample_across_a_boundary_is_split_by_length() -> None:
    samples = [
        {"period_s": 1.0, "start_m": 0.00, "end_m": 0.07, "drilling": True, "work_j": (70.0,)},
        # 3 cm in the first interval, 6 cm in the second
        {
            "period_s": 3.0,
            "start_m": 0.07,
            "end_m": 0.16,
            "drilling": True,
            "values": (4.0,),
            "work_j": (90.0,),
            "truth": (),
        },
    ]
    first, second = aggregate(samples)
    assert (first.index, second.index) == (0, 1)
    assert first.new_length_m == pytest.approx(0.10)
    assert second.new_length_m == pytest.approx(0.06)
    assert first.t_valid_s == pytest.approx(1.0 + 3.0 / 3.0)
    assert second.t_valid_s == pytest.approx(2.0)
    assert first.work(0) == pytest.approx(70.0 + 30.0)
    assert second.work(0) == pytest.approx(60.0)
    assert first.work(0) + second.work(0) == pytest.approx(160.0)
    # Channel means are weighted by new length.
    assert first.channel_mean(0) == pytest.approx((0.07 * 1.0 + 0.03 * 4.0) / 0.10)
    assert second.channel_mean(0) == pytest.approx(4.0)
    # The sample is counted once, where it ends.
    assert (first.n_samples, second.n_samples) == (1, 1)


def test_a_sample_across_several_intervals_and_the_end_of_the_hole() -> None:
    rows = aggregate(
        [{"period_s": 2.0, "start_m": 0.05, "end_m": 0.30, "drilling": True, "work_j": (50.0,)}],
        length_m=0.30,
    )
    assert [row.index for row in rows] == [0, 1, 2]
    assert [row.new_length_m for row in rows] == pytest.approx([0.05, 0.10, 0.10])
    assert sum(row.work(0) for row in rows) == pytest.approx(50.0)
    assert sum(row.t_total_s for row in rows) == pytest.approx(2.0)
    logger = DepthAggregator(0.10, 0.25, n_channels=0)
    assert logger.last_index == 2
    assert logger.bounds(2) == pytest.approx((0.20, 0.25))


def test_non_drilling_time_work_and_blank_values() -> None:
    samples = [
        {"period_s": 1.0, "start_m": 0.0, "end_m": 0.04, "drilling": True, "work_j": (10.0,)},
        {
            "period_s": 2.0,
            "start_m": 0.04,
            "end_m": 0.04,
            "drilling": False,
            "values": (9.0,),
            "work_j": (7.0,),
            "bits": 16,
        },
        {
            "period_s": 1.0,
            "start_m": 0.04,
            "end_m": 0.08,
            "drilling": True,
            "values": (NAN,),
            "work_j": (10.0,),
        },
    ]
    (row,) = aggregate(samples)
    assert row.work(0) == pytest.approx(20.0)
    assert row.work_lost_j == pytest.approx(7.0)
    assert row.t_total_s == pytest.approx(4.0)
    assert row.t_valid_s == pytest.approx(2.0)
    # The blank is left out and the value of the stop has no length: no interpolation.
    assert row.channel_mean(0) == pytest.approx(1.0)
    assert row.n_missing == 1
    assert row.quality == 16
    # No new length under the bit: its share is the share of the time, so that a bit
    # of the quality word never has a share of zero.
    assert row.bit_fraction(16) == pytest.approx(0.5)
    # A work that cannot be derived in a drilling sample blanks the interval work.
    (row,) = aggregate([{**samples[0], "work_j": (NAN,)}, samples[2]])
    assert np.isnan(row.work(0))


def test_an_interval_without_new_length_uses_time_weights() -> None:
    samples = [
        {"period_s": 1.0, "start_m": 0.2, "end_m": 0.2, "drilling": False, "values": (2.0,)},
        {
            "period_s": 3.0,
            "start_m": 0.2,
            "end_m": 0.2,
            "drilling": False,
            "values": (6.0,),
            "bits": 2,
        },
    ]
    (row,) = aggregate(samples)
    assert row.index == 2
    assert row.new_length_m == 0.0
    assert row.channel_mean(0) == pytest.approx(5.0)
    assert row.bit_fraction(2) == pytest.approx(0.75)


def test_a_new_pass_starts_a_new_row_and_callbacks_fire() -> None:
    closed: list[tuple[int, int]] = []
    logger = DepthAggregator(
        0.10, 1.0, n_channels=0, on_interval=lambda row: closed.append((row.pass_id, row.index))
    )
    logger.add(1, 1.0, 0.00, 0.12, True, ())
    assert closed == [(1, 0)]
    logger.add(2, 1.0, 0.02, 0.05, False, ())  # second pass through drilled depth
    logger.add(1, 1.0, 0.12, 0.15, True, ())
    logger.close()
    assert closed == [(1, 0), (1, 1), (2, 0), (1, 1)]


def test_bit_4_by_time_matches_the_shared_rule() -> None:
    interval = pd.DataFrame(
        {
            "from_md_m": [0.0, 0.1, 0.2],
            "to_md_m": [0.1, 0.2, 0.3],
            "new_length_m": [0.1, 0.1, 0.1],
            "t_valid_s": [5.0, 5.0, 5.0],
            "t_total_s": [5.0, 10.0, NAN],
        }
    )
    assert q.non_drilling_fraction(interval) == pytest.approx([0.0, 0.5, 0.0])


def test_depth_tracker_removes_a_jump() -> None:
    limit = depth_step_limit_m(feed_speed_max_m_s=0.05, period_s=0.1, resolution_m=1e-4)
    assert limit == pytest.approx(0.0077)
    tracker = DepthTracker(limit, 1e-4)
    depth = 0.0
    flags = []
    for i in range(40):
        depth += 0.002
        measured = depth + (0.5 if 10 <= i < 25 else 0.0)
        flags.append(tracker.update(measured, new_depth=True))
        assert tracker.bottom_m == pytest.approx(depth, abs=0.0021)
    assert flags == [False] * 10 + [True] * 15 + [False] * 15
    assert tracker.offset_m == 0.0
    # The bottom never falls and only grows in a state that makes new depth.
    tracker.update(depth - 0.004, new_depth=True)
    assert tracker.bottom_m == pytest.approx(depth)
    tracker.update(depth + 0.001, new_depth=False)
    assert tracker.bottom_m == pytest.approx(depth)


# ------------------------------------------------------------------ contract files


def sample_log(n: int = 30, period_s: float = 0.1) -> dict[str, pd.DataFrame]:
    """A hand-made time log of two holes drilled at 2 cm/s, with its hole table."""
    frames = []
    for h, hole_id in enumerate(("H1", "H2")):
        depth = 0.002 * np.arange(1, n + 1)
        frames.append(
            pd.DataFrame(
                {
                    "hole_id": hole_id,
                    "pass_id": 1,
                    "t_s": 100.0 * h + period_s * np.arange(1, n + 1),
                    "seq": n * h + np.arange(1, n + 1),
                    "md_m": depth,
                    "bottom_m": depth,
                    "rod_count": 1,
                    "mode": "const_feed_force",
                    "feed_cmd": 60e5,
                    "rpm_cmd": 120.0,
                    "p_feed_A": 55e5,
                    "rop_m_s": 0.02,
                    "quality": 0,
                }
            )
        )
    hole = pd.DataFrame(
        {
            "hole_id": ["H1", "H2"],
            "config_id": ["C1", "C1"],
            "t_start_s": [0.0, 100.0],
            "t_end_s": [3.0, 103.0],
        }
    )
    return {"sample": pd.concat(frames, ignore_index=True), "hole": hole}


DOCUMENTS = {
    "C1": {
        "limits": {"feed_speed_max_m_s": 0.05},
        "channels": {"md_m": {"range": [0.0, 30.0], "resolution": 1e-4}},
    }
}


def sample_findings(log: dict[str, pd.DataFrame]) -> dict[str, dict[str | None, int]]:
    report = check_log(log, DOCUMENTS)
    out: dict[str, dict[str | None, int]] = {}
    for finding in report.findings:
        if finding.table == "sample":
            out.setdefault(finding.check, {})[finding.hole_id] = finding.count
    return out


def test_time_log_columns_and_time_format(tmp_path: Path) -> None:
    sample = sample_log()["sample"]
    sample["t_s"] = sample["t_s"] + 123456.0  # six significant digits would lose 0.1 s
    assert tables.validate("sample", sample) == []
    path = write_table("sample", sample, tmp_path)
    assert path == tmp_path / "log" / "sample.csv"
    header, first = path.read_text(encoding="utf-8").splitlines()[:2]
    assert header == (
        "hole_id,pass_id,t_s,seq,md_m,bottom_m,rod_count,mode,feed_cmd,rpm_cmd,"
        "p_feed_A,rop_m_s,quality"
    )
    assert first.split(",")[2] == "123456.100"
    back = read_table("sample", path)
    assert np.allclose(np.diff(back["t_s"][:30]), 0.1)
    assert back["seq"].tolist() == sample["seq"].tolist()


def test_shared_columns_of_the_time_tables() -> None:
    measured = set(tables.SAMPLE.column_names)
    truth = set(tables.SAMPLE_TRUTH.column_names)
    assert measured & truth <= tables.SHARED_COLUMNS
    assert tables.SAMPLE.key == tables.SAMPLE_TRUTH.key == ("hole_id", "pass_id", "t_s", "seq")
    assert set(tables.TIME_TABLES) <= set(tables.OPTIONAL_TABLES)


def test_a_clean_time_log_has_no_findings() -> None:
    assert sample_findings(sample_log()) == {}


def test_clock_reset_in_the_time_log() -> None:
    log = sample_log()
    sample = log["sample"]
    sample.loc[(sample["hole_id"] == "H2") & (sample["seq"] >= 45), "t_s"] -= 2.0
    assert sample_findings(log) == {"clock_reset": {"H2": 1}}


def test_missing_and_repeated_sequence_numbers() -> None:
    log = sample_log()
    log["sample"] = log["sample"].drop(index=[10, 11]).reset_index(drop=True)
    assert sample_findings(log) == {"sequence_gap": {"H1": 1}}
    log = sample_log()
    log["sample"].loc[40, "seq"] = 40
    found = sample_findings(log)
    assert found["duplicate"] == {"H2": 1}
    assert found["sequence_gap"] == {"H2": 1}  # the next number skips one


def test_depth_jump_and_bottom_decrease() -> None:
    log = sample_log()
    sample = log["sample"]
    rows = (sample["hole_id"] == "H1") & sample["seq"].between(11, 15)
    sample.loc[rows, "md_m"] += 0.3
    found = sample_findings(log)
    assert found == {"depth_jump": {"H1": 5}}
    limit = depth_step_limit_m(0.05, 0.1, 1e-4)
    flags = depth_jump_flags(sample.loc[sample["hole_id"] == "H1", "md_m"].to_numpy(), limit, 1e-4)
    assert np.flatnonzero(flags).tolist() == [10, 11, 12, 13, 14]

    sample.loc[rows, "bottom_m"] -= 0.01
    assert sample_findings(log)["bottom_decrease"] == {"H1": 1}


def test_sample_flags_reach_the_depth_log() -> None:
    log = sample_log()
    sample = log["sample"]
    sample.loc[sample["seq"].between(11, 15), "md_m"] += 0.3
    log["rig_config"] = pd.DataFrame({"config_id": ["C1"], "method": ["TH"]})
    log["interval"] = pd.DataFrame(
        {
            "hole_id": ["H1", "H1", "H2", "H2"],
            "pass_id": 1,
            "config_id": "C1",
            "from_md_m": [0.0, 0.05, 0.0, 0.05],
            "to_md_m": [0.05, 0.10, 0.05, 0.10],
            "new_length_m": [0.05, 0.01, 0.05, 0.01],
            "quality": 0,
        }
    )
    report = check_log(log, DOCUMENTS)
    assert report.quality is not None
    depth_error = (report.quality["quality"].to_numpy() & int(q.QualityBit.DEPTH_ERROR)) != 0
    assert depth_error.tolist() == [True, False, False, False]


# ------------------------------------------------------------------------- config


def test_sample_rate_settings() -> None:
    raw = kit_raw(equipment=[KIT_TOP_HAMMER])
    assert Scenario.model_validate(raw).rig_configs()[0].logger.time_rate_hz is None
    raw["engine"] = {"kind": "time_domain"}
    assert Scenario.model_validate(raw).rig_configs()[0].logger.time_rate_hz == 10.0
    raw["logging"] = {**raw.get("logging", {}), "time_rate_hz": 20.0}
    assert Scenario.model_validate(raw).rig_configs()[0].logger.time_rate_hz == 20.0
    raw["equipment"][0]["logger"] = {"time_rate_hz": 50.0}
    assert Scenario.model_validate(raw).rig_configs()[0].logger.time_rate_hz == 50.0
    raw["equipment"][0]["logger"] = {"time_rate_hz": 30.0}  # 33.3 ms is not n x 5 ms
    with pytest.raises(ValidationError, match=r"sample period.*engine\.dt_s"):
        Scenario.model_validate(raw)
