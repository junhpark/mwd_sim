"""Re-entry and faults of the measurement (docs/PHASE3.md, work item 10): the command
``reenter``, the injections ``sensor_frozen`` and ``depth_jump``, and the logger's
rules for them."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from mwd_sim.config import Scenario
from mwd_sim.contract.check import check_log
from mwd_sim.control.state_machine import DRILL, POSITION, REENTRY
from mwd_sim.measurement.logger import DepthTracker, RepeatDetector, depth_step_limit_m
from mwd_sim.measurement.sensors import SampleStage, SensorChain

from .conftest import KIT_ROTARY, KIT_TOP_HAMMER
from .test_control import Recorder, drilling
from .test_cuttings import cuttings_raw, scripted
from .test_time_domain import KEY, KIT_DTH, run, samples, time_raw

BIT_DEPTH_ERROR, BIT_REENTRY = 2, 8

# ------------------------------------------------------------------- logger rules


def test_repeat_detector_needs_noise_and_a_run_of_samples() -> None:
    # Channel 0 has noise above its resolution, channel 1 has none, channel 2 has a
    # resolution that is coarser than its noise.
    detector = RepeatDetector([0.01, 0.0, 0.01], [0.1, 0.1, 5.0], n_samples=4)
    for k in range(3):
        detector.update([100.0, 100.0, 100.0], 0.1 * k, 1.0 + k)
        assert not any(detector.frozen(i) for i in range(3))
    detector.update([100.0, 100.0, 100.0], 0.3, 4.0)
    assert [detector.frozen(i) for i in range(3)] == [True, False, False]
    # The run started with its first sample.
    assert (detector.t_start_s[0], detector.md_start_m[0]) == (0.0, 1.0)
    detector.update([100.1, 100.0, 100.0], 0.4, 5.0)
    assert not detector.frozen(0)
    assert detector.t_start_s[0] == 0.4


def test_repeat_detector_skips_zero_and_blank_values() -> None:
    detector = RepeatDetector([0.05], [0.1], n_samples=3)
    for k in range(10):
        detector.update([0.0], 0.1 * k, 0.0)  # a drive that is off
        assert not detector.frozen(0)
    for k in range(10):
        detector.update([float("nan")], 0.1 * k, 0.0)
        assert not detector.frozen(0)


def test_a_frozen_chain_and_a_held_sample() -> None:
    chain = SensorChain([1.0, 1.0], [0.0, 0.0], [0.0, 0.0], [0.0, 0.0], 0.01)
    chain.prime([5.0, 7.0])
    chain.frozen, chain.frozen_value = 1, 7.0
    means = [0.0, 0.0]
    for k in range(10):
        chain.step([5.0 + k, 70.0 + k])
    assert chain.out == [14.0, 7.0]
    chain.close(10, means)
    assert means == pytest.approx([9.5, 7.0])


def test_the_tracker_takes_a_jump_out_and_puts_it_back() -> None:
    limit = depth_step_limit_m(0.05, 0.1, 1e-4)
    tracker = DepthTracker(limit, 1e-4)
    md, flags, bottoms = 0.0, [], []
    for k in range(60):
        md += 0.002
        jump = 0.5 if 20 <= k < 40 else 0.0
        flags.append(tracker.update(md + jump, True))
        bottoms.append(tracker.bottom_m)
    assert flags == [False] * 20 + [True] * 20 + [False] * 20
    assert np.diff(bottoms) == pytest.approx(0.002, abs=1e-9)
    assert tracker.offset_m == 0.0


# ------------------------------------------------------------------ state machine


def test_reenter_pulls_back_raises_the_pass_and_ends_on_contact() -> None:
    rec = Recorder()
    sm = rec.machine()
    drilling(sm, 0.0)
    assert sm.state == DRILL
    assert sm.request("reenter")
    assert (sm.state, sm.retracting, sm.pass_id) == (POSITION, True, 1)
    assert sm.rotating and not sm.driving
    assert not sm.request("reenter")  # not while the bit is away
    drilling(sm, 2.0, bit_md_m=1.0)
    assert sm.state == POSITION
    drilling(sm, 2.0, bit_md_m=0.0)
    assert (sm.state, sm.retracting, sm.pass_id) == (REENTRY, False, 2)
    assert sm.driving and sm.rotating
    drilling(sm, 2.0, p_feed_pa=10.0e5, bit_md_m=1.0)  # free flight: no pressure
    assert sm.state == REENTRY
    drilling(sm, 2.0, bit_md_m=2.0)
    assert sm.state == DRILL
    assert rec.log == [("open", "reentry"), ("close", "reentry", "done")]


def test_a_hole_that_ends_during_a_reentry_closes_the_event() -> None:
    rec = Recorder()
    sm = rec.machine()
    drilling(sm, 0.0)
    sm.request("reenter")
    sm.finish("stopped")
    assert rec.log == [("open", "reentry"), ("close", "reentry", ""), ("end", "stopped")]
    assert not sm.retracting


# ------------------------------------------------------------------------- engine


@pytest.mark.parametrize("equipment", [KIT_ROTARY, KIT_DTH])
def test_reentry_of_the_air_flushed_methods(equipment: dict[str, Any]) -> None:
    result = run(scripted(equipment, {"type": "reenter"}, length_m=0.4))
    table = samples(result)
    order = table["state"].loc[table["state"].shift() != table["state"]].tolist()
    assert order == ["APPROACH", "DRILL", "POSITION", "REENTRY", "DRILL", "END"]
    away = table[table["state"].isin(["POSITION", "REENTRY"])].iloc[2:-1]
    assert (away["air_q_ref"] > 0).all()  # the air keeps flushing
    assert (away["wob_true_N"] == 0.0).all()
    interval = result.interval
    second = interval[interval["pass_id"] == 2]
    assert second["new_length_m"].sum() == pytest.approx(0.1, abs=1e-3)
    assert interval["new_length_m"].sum() == pytest.approx(0.4, abs=1e-9)
    again = second[second["to_md_m"] <= 0.3 + 1e-9]
    assert ((again["quality"] & BIT_REENTRY) > 0).all()
    assert (again["new_length_m"] == 0.0).all()
    assert [f for f in check_log(result.log).findings if f.severity == "error"] == []
    # The truth rows stay one to one with the measured rows.
    assert len(interval.merge(result.interval_truth, on=KEY, validate="one_to_one")) == len(
        interval
    )


def test_a_reentry_keeps_the_energy_and_the_mass_balance() -> None:
    result = run(scripted(KIT_TOP_HAMMER, {"type": "reenter"}, length_m=0.4))
    totals = result.steps["H001"]
    rig = result.rig_configs[0]
    truth = result.interval_truth
    energy = (truth["se_true_MPa"] * 1e6 * rig.bit_area_m2 * truth["rock_length_m"]).sum()
    assert energy == pytest.approx(totals.energy_j, rel=1e-6)
    residual = totals.cuttings_in_kg - totals.cuttings_out_kg - totals.cuttings_left_kg
    assert abs(residual) <= 1e-9 * totals.cuttings_in_kg


def faulty(injection: dict[str, Any], **noise: Any) -> dict[str, Any]:
    raw = time_raw(KIT_TOP_HAMMER, 0.8)
    raw["effects"]["sensor_noise"] = {
        "enabled": True, "noise_cv": 0.01, "p_dropout": 0.0, "p_spike": 0.0, **noise,
    }  # fmt: skip
    raw["effects"]["injections"] = [injection]
    return raw


def test_a_frozen_feed_pressure_is_what_the_controller_reads() -> None:
    fault = {"type": "sensor_frozen", "channel": "p_feed_A", "at_md_m": 0.3, "duration_s": 4.0}
    result = run(faulty(fault))
    events = result.log["event"]
    frozen = events[events["type"] == "value_frozen"]
    assert list(frozen["result"]) == ["p_feed_A"]
    start, end = frozen["t_start_s"].iloc[0], frozen["t_end_s"].iloc[0]
    assert end - start == pytest.approx(4.0, abs=0.25)
    sample = result.log["sample"]
    during = sample[sample["t_s"].between(start, end - 0.05)]
    assert during["p_feed_A"].nunique() == 1
    assert during["rpm"].nunique() > 5  # the other channels are alive
    truth = result.truth["event_truth"]
    fault_row = truth[truth["type"] == "sensor_fault"].iloc[0]
    assert (fault_row["cause"], fault_row["channel"]) == ("frozen", "p_feed_A")
    assert np.isnan(fault_row["magnitude"])


def test_without_noise_the_logger_cannot_tell_a_frozen_channel() -> None:
    fault = {"type": "sensor_frozen", "channel": "rpm", "at_md_m": 0.3, "duration_s": 4.0}
    result = run(faulty(fault, enabled=False))
    assert "value_frozen" not in set(result.log["event"]["type"])
    truth = result.truth["event_truth"]
    assert list(truth[truth["type"] == "sensor_fault"]["cause"]) == ["frozen"]


def test_a_fault_that_is_open_at_the_end_of_the_hole_is_closed() -> None:
    fault = {"type": "depth_jump", "at_md_m": 0.6, "size_m": -0.2, "duration_s": 600.0}
    result = run(faulty(fault))
    events = result.log["event"]
    jump = events[events["type"] == "depth_jump"].iloc[0]
    assert jump["t_end_s"] == pytest.approx(result.log["hole"]["t_end_s"].iloc[0])
    # Events are written in the order in which they started.
    assert events["t_start_s"].is_monotonic_increasing
    sample = result.log["sample"]
    assert sample["bottom_m"].max() == pytest.approx(0.8, abs=1e-3)
    assert sample["bottom_m"].diff().min() >= 0.0
    marked = sample[(sample["quality"] & BIT_DEPTH_ERROR) > 0]
    assert marked["bottom_m"].min() == pytest.approx(0.6, abs=5e-3)
    truth = result.truth["event_truth"]
    fault_row = truth[truth["type"] == "sensor_fault"].iloc[0]
    assert (fault_row["cause"], fault_row["magnitude"]) == ("depth_jump", -0.2)
    assert fault_row["md_end_m"] == pytest.approx(0.8, abs=2e-3)
    assert [f for f in check_log(result.log).findings if f.severity == "error"] == []


def test_faults_draw_no_random_numbers() -> None:
    """The channels without a fault read the same with and without the injection."""
    fault = {"type": "sensor_frozen", "channel": "rpm", "at_md_m": 0.3, "duration_s": 2.0}
    with_fault = run(faulty(fault)).log["sample"]
    raw = faulty(fault)
    raw["effects"]["injections"] = []
    without = run(raw).log["sample"]
    assert len(with_fault) == len(without)
    assert with_fault["p_rot_in"].equals(without["p_rot_in"])
    assert not with_fault["rpm"].equals(without["rpm"])


# ------------------------------------------------------------------------- config


def test_fault_injections_are_checked() -> None:
    def bad(injection: dict[str, Any], match: str) -> None:
        raw = time_raw(KIT_TOP_HAMMER, 0.8)
        raw["effects"]["injections"] = [injection]
        with pytest.raises(ValidationError, match=match):
            Scenario.model_validate(raw)

    bad({"type": "sensor_frozen", "channel": "md_m", "at_md_m": 0.3, "duration_s": 1}, "one of")
    bad({"type": "sensor_frozen", "channel": "rpm", "at_md_m": 0.3}, "duration_s")
    bad({"type": "depth_jump", "at_md_m": 0.3, "size_m": 0.0, "duration_s": 1}, "must not be zero")
    bad({"type": "depth_jump", "at_md_m": 0.3, "size_m": 0.5, "duration_s": 0}, "duration_s")
    # A channel that the method does not have is found when the hole is set up.
    raw = time_raw(KIT_TOP_HAMMER, 0.8)
    raw["effects"]["injections"] = [
        {"type": "sensor_frozen", "channel": "air_p", "at_md_m": 0.3, "duration_s": 1}
    ]
    with pytest.raises(ValueError, match="channel 'air_p'.*not a channel of configuration"):
        run(raw)
    # The quasi-static engine has neither faults of this kind nor a re-entry.
    for key, value in (
        ("effects", {"injections": [{"type": "depth_jump", "at_md_m": 0.3, "size_m": 0.5,
                                     "duration_s": 1}]}),
        ("operation", {"actions": [{"type": "reenter", "hole_id": "H001", "at_md_m": 0.3}]}),
    ):  # fmt: skip
        raw = cuttings_raw(KIT_TOP_HAMMER)
        raw["engine"]["kind"] = "quasi_static"
        raw["effects"]["cuttings"] = {"enabled": False}
        raw[key] = {**raw.get(key, {}), **value}
        with pytest.raises(ValidationError, match="only has a meaning in the time-domain"):
            Scenario.model_validate(raw)


def test_the_stage_holds_the_last_value_of_a_frozen_channel() -> None:
    from mwd_sim.config import SensorNoiseConfig

    stage = SampleStage([0.0, 0.0], [10.0, 10.0], [0.1, 0.1], [0.0, 0.0], SensorNoiseConfig(), None)
    stage.apply([1.23, 4.56])
    assert stage.values == pytest.approx([1.2, 4.6])
    stage.hold = 0
    stage.apply([9.0, 9.0])
    assert stage.values == pytest.approx([1.2, 9.0])
    stage.hold = -1
    stage.apply([12.0, 9.0])
    assert stage.values == pytest.approx([10.0, 9.0])
    assert stage.saturated == [True, False]
