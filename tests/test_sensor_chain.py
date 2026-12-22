"""Sensor chain and samples of the time-domain engine (docs/PHYSICS.md §11.4, eq. L2;
docs/PHASE3.md, work item 5)."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pytest

from mwd_sim.config import Scenario, SensorNoiseConfig
from mwd_sim.contract.check import check_log
from mwd_sim.engine import RunResult, run_scenario
from mwd_sim.measurement import quality as q
from mwd_sim.measurement.logger import DepthAggregator, DepthTracker
from mwd_sim.measurement.sensors import (
    FAULT_DROPOUT,
    FAULT_SPIKE,
    SampleNoise,
    SampleStage,
    SensorChain,
    quantize,
)

from .conftest import KIT_ROTARY, KIT_TOP_HAMMER, kit_raw
from .test_time_domain import KEY, samples, time_raw

DT = 0.005
QUIET = SensorNoiseConfig(enabled=False)


def run(raw: dict[str, Any]) -> RunResult:
    return run_scenario(Scenario.model_validate(raw), keep_steps=True)


# ------------------------------------------------------------------ chain parts


def test_gain_offset_and_lag() -> None:
    chain = SensorChain([2.0, 1.0], [1.0, 0.0], [0.0, 0.1], [0.0, 0.0], DT)
    chain.prime([0.0, 0.0])
    assert chain.out == [1.0, 0.0]
    for _ in range(20):  # one time constant of the second channel
        chain.step([3.0, 1.0])
    assert chain.out[0] == 7.0  # gain and offset, no lag
    assert chain.out[1] == pytest.approx(1.0 - np.exp(-1.0), rel=1e-12)
    means = [0.0, 0.0]
    chain.close(20, means)
    assert means[0] == 7.0 and 0.0 < means[1] < chain.out[1]


def test_pure_delay_is_a_ring_buffer() -> None:
    chain = SensorChain([1.0], [0.0], [0.0], [0.4], DT)
    chain.prime([0.0])
    seen = []
    for k in range(200):
        chain.step([1.0 if k >= 50 else 0.0])
        seen.append(chain.out[0])
    assert seen.index(1.0) == 50 + 80  # 0.4 s are 80 steps


def depth_log_of_a_step(delay_s: float) -> list[float]:
    """A bit that advances at 0.05 m/s while a channel steps from 0 to 1 at 0.5 m:
    interval means of that channel in a depth log of 1 cm (§13 L1)."""
    speed, period, n_sample = 0.05, 0.1, 20
    chain = SensorChain([1.0], [0.0], [0.0], [delay_s], DT)
    chain.prime([0.0])
    stage = SampleStage([0.0], [10.0], [0.0], [0.0], QUIET, None)
    tracker = DepthTracker(0.02, 1e-4)
    aggregator = DepthAggregator(0.01, 1.0, n_channels=1, n_work=0)
    means = [0.0]
    x = 0.0
    for i in range(1, round(20.0 / DT) + 1):
        x += speed * DT
        chain.step([1.0 if x >= 0.5 else 0.0])
        if i % n_sample == 0:
            before = tracker.bottom_m
            tracker.update(quantize(x, 1e-4), True)
            chain.close(n_sample, means)
            stage.apply(means)
            aggregator.add(1, period, before, tracker.bottom_m, True, stage.values)
    aggregator.close()
    return [row.channel_mean(0) for row in aggregator.rows]


def test_a_delay_moves_a_step_along_the_depth_log() -> None:
    """§13 L1: at 0.05 m/s a delay of 0.4 s is a spatial error of 2 cm."""
    plain = depth_log_of_a_step(0.0)
    delayed = depth_log_of_a_step(0.4)
    assert len(plain) == len(delayed) == 100
    first = next(i for i, v in enumerate(plain) if v > 0.5)
    first_delayed = next(i for i, v in enumerate(delayed) if v > 0.5)
    assert first == 50 and first_delayed == 52
    assert np.array(plain[first:]) == pytest.approx(1.0)
    assert np.array(delayed[first_delayed + 1 :]) == pytest.approx(1.0)
    assert max(plain[:first]) == 0.0 and max(delayed[:first_delayed]) < 0.5


def test_saturation_and_quantization() -> None:
    stage = SampleStage([0.0, 0.0], [100.0, 100.0], [0.5, 0.0], [0.0, 0.0], QUIET, None)
    assert stage.apply([42.26, 120.0]) is True
    assert stage.values == [42.5, 100.0]
    assert stage.saturated == [False, True]
    assert stage.apply([-3.0, 99.9]) is True
    assert stage.values == [0.0, 99.9] and stage.saturated == [True, False]
    # A value that rounds up to the top of the range counts as cut, as the checker reads it.
    assert stage.apply([99.9, 0.0]) is True and stage.values[0] == 100.0


def test_sample_noise_is_drawn_per_sample() -> None:
    cfg = SensorNoiseConfig(noise_cv=0.05, p_dropout=0.2, p_spike=0.2)
    one = SampleNoise(np.random.default_rng(3), 4, cfg)
    two = SampleNoise(np.random.default_rng(3), 4, cfg)
    rows = [one.row() for _ in range(600)]  # crosses two block borders
    assert rows == [two.row() for _ in range(600)]
    assert len({row[0][0] for row in rows}) == 600
    stage = SampleStage([0.0] * 4, [1e9] * 4, [0.0] * 4, [0.05] * 4, cfg, one)
    kinds: set[int] = set()
    for _ in range(100):
        stage.apply([10.0] * 4)
        kinds |= set(stage.fault)
        for value, kind, factor in zip(stage.values, stage.fault, stage.factor, strict=True):
            if kind == FAULT_DROPOUT:
                assert np.isnan(value)
            elif kind == FAULT_SPIKE:
                assert value == pytest.approx(10.0 * factor) and factor > 5.0
            else:
                assert value == pytest.approx(10.0 * factor) and 0.7 < factor < 1.4
    assert kinds == {0, FAULT_DROPOUT, FAULT_SPIKE}


# --------------------------------------------------------------------- in a run


def test_recorded_values_are_multiples_of_the_resolution() -> None:
    raw = time_raw(KIT_TOP_HAMMER, 1.0)
    raw["effects"]["sensor_noise"] = {"enabled": True}
    result = run(raw)
    (rig,) = result.rig_configs
    sample = result.log["sample"]
    for name in (*rig.installed, "md_m", "bottom_m"):
        resolution = rig.sensors["md_m" if name == "bottom_m" else name].resolution
        counts = sample[name].dropna().to_numpy() / resolution
        assert counts == pytest.approx(np.round(counts), abs=1e-6), name
    assert sample["p_feed_A"].nunique() > 10


def saturated_run() -> RunResult:
    raw = time_raw(KIT_ROTARY, 1.0)
    raw["equipment"][0]["sensors"] = {"range": {"p_rot_in": [0.0, 1.0e7]}}  # true: 129 bar
    return run(raw)


def test_a_value_beyond_the_range_is_cut_and_flagged() -> None:
    result = saturated_run()
    sample = result.log["sample"]
    drilling = sample[sample["state"] == "DRILL"].iloc[5:]
    assert (drilling["p_rot_in"] == 1.0e7).all()
    assert (drilling["quality"] & int(q.QualityBit.SATURATED) > 0).all()
    truth = samples(result)
    assert truth["torque_head_true_Nm"].max() > 5000.0  # the true torque is not cut
    log = result.interval.iloc[3:]
    assert (log["p_rot_in"] == 1.0e7).all()
    # What is derived from the cut channel stays blank; the rest is there.
    assert log["torque_bit_Nm"].isna().all() and log["work_rot_J"].isna().all()
    assert log["se_MPa"].isna().all()
    assert log["wob_N"].notna().all() and log["work_axial_J"].notna().all()
    assert (log["quality"] & int(q.QualityBit.SATURATED) > 0).all()
    assert log["qfrac_saturated"].to_numpy() == pytest.approx(1.0)
    report = check_log(result.log)
    assert report.errors == () and report.quality_changed == 0


def test_the_checker_reads_the_range_of_the_configuration(tmp_path: Any) -> None:
    from mwd_sim.contract.check import check_run
    from mwd_sim.contract.writer import write_run

    write_run(saturated_run(), tmp_path)
    data, report = check_run(tmp_path)
    assert report.errors == ()
    assert report.quality_changed == 0
    assert (data.log["interval"]["quality"] & 16).any()


def noisy_raw(dt_s: float, noise: bool) -> dict[str, Any]:
    raw = time_raw(KIT_TOP_HAMMER, 1.0)
    raw["engine"]["dt_s"] = dt_s
    raw["effects"]["sensor_noise"] = {"enabled": noise, "noise_cv": 0.05}
    return raw


def test_noise_does_not_depend_on_the_internal_step() -> None:
    """The noise factor of each sample is the same after halving the step."""
    factors = []
    for dt in (0.005, 0.0025):
        noisy = run(noisy_raw(dt, True)).log["sample"]
        clean = run(noisy_raw(dt, False)).log["sample"]
        drilling = (clean["state"] == "DRILL").to_numpy()
        ratio = (
            noisy.loc[drilling, ["p_feed_A", "p_perc", "rpm"]]
            / clean.loc[drilling].loc[:, ["p_feed_A", "p_perc", "rpm"]]
        )
        factors.append(ratio.to_numpy()[:150])
    coarse, fine = factors
    both = np.isfinite(coarse) & np.isfinite(fine)
    assert both.mean() > 0.98
    assert np.std(np.log(coarse[both])) == pytest.approx(0.05, rel=0.25)
    # The same draws: the factors agree to the resolution of the channels.
    assert coarse[both] == pytest.approx(fine[both], abs=2e-3)
    assert np.array_equal(np.isfinite(coarse), np.isfinite(fine))


def test_random_faults_are_truth_events() -> None:
    raw = time_raw(KIT_TOP_HAMMER, 1.0)
    raw["effects"]["sensor_noise"] = {"enabled": True, "p_dropout": 0.3, "p_spike": 0.05}
    result = run(raw)
    sample = result.log["sample"]
    (rig,) = result.rig_configs
    blank = int(sample[list(rig.installed)].isna().sum().sum())
    events = result.truth["event_truth"]
    faults = events[events["type"] == "sensor_fault"]
    dropouts = faults[faults["cause"] == "dropout"]
    assert blank > 100
    # Samples in a row are one event, so there are fewer events than blank values.
    assert 0.4 * blank < len(dropouts) < blank
    assert set(faults["cause"]) == {"dropout", "spike"}
    assert set(faults["channel"]) == set(rig.installed)
    assert (faults["md_end_m"] >= faults["md_start_m"]).all()
    spikes = faults[faults["cause"] == "spike"]
    assert (spikes["magnitude"] > 5.0).all()
    assert "sensor_fault" not in set(result.log["event"]["type"])
    assert result.interval["missing_frac"].max() > 0
    assert check_log(result.log).errors == ()
    # Blank values are left out of the interval means: nothing is interpolated.
    assert result.interval["p_feed_A"].notna().all()


def test_channel_settings_of_the_configuration() -> None:
    raw = time_raw(KIT_TOP_HAMMER, 0.6)
    raw["effects"]["sensor_noise"] = {"enabled": True, "p_dropout": 0.0, "p_spike": 0.0}
    plain = run(raw)
    raw["equipment"][0]["sensors"] = {
        "gain": {"p_perc": 1.1},
        "offset": {"p_feed_B": 2.0e5},
        "noise_cv": {"rpm": 0.0, "freq_hz": 0.0},
        "tau_s": {"p_feed_A": 0.0},
    }
    result = run(raw)
    a = plain.log["sample"][plain.log["sample"]["state"] == "DRILL"]
    b = result.log["sample"][result.log["sample"]["state"] == "DRILL"]
    n = min(len(a), len(b)) - 5
    assert (b["p_perc"].iloc[5:n] / a["p_perc"].iloc[5:n]).to_numpy() == pytest.approx(
        1.1, rel=2e-3
    )
    assert np.median(b["p_feed_B"] - a["p_feed_B"]) == pytest.approx(2.0e5, rel=0.1)
    assert b["rpm"].iloc[5:n].std() < 0.1 < a["rpm"].iloc[5:n].std()
    # The gain and the offset are in the truth document only.
    from mwd_sim.contract.writer import rig_config_document, rig_truth_document

    truth = rig_truth_document(result.rig_configs)["J1-A"]["sensor_chain"]
    assert truth["p_perc"]["gain"] == 1.1 and truth["p_feed_B"]["offset"] == 2.0e5
    assert truth["p_feed_A"]["tau_s"] == 0.0 and truth["rpm"]["tau_s"] == 0.05
    document = rig_config_document(result.rig_configs[0], ["p_perc"])
    assert "gain" not in document["channels"]["p_perc"]


def test_only_installed_channels_are_columns() -> None:
    raw = time_raw(KIT_ROTARY, 0.5)
    raw["equipment"][0]["sensors"] = {"installed": ["rpm", "p_feed_A", "p_rot_in"]}
    result = run(raw)
    measured = {"p_feed_A", "p_feed_B", "p_rot_in", "p_rot_out", "rpm"}
    assert measured & set(result.log["sample"].columns) == {"p_feed_A", "p_rot_in", "rpm"}
    log = result.interval
    assert measured & set(log.columns) == {"p_feed_A", "p_rot_in", "rpm"}
    # Without the return pressures nothing can be derived.
    assert log["wob_N"].isna().all() and log["torque_bit_Nm"].isna().all()
    assert log["se_MPa"].isna().all()
    assert (log["rop_m_s"] > 0).all() and (log["missing_frac"] == 0).all()
    assert check_log(result.log).errors == ()


def test_a_logger_without_state_export() -> None:
    raw = time_raw(KIT_TOP_HAMMER, 0.5)
    raw["equipment"][0]["logger"]["exports_state"] = False
    result = run(raw)
    assert "state" not in result.log["sample"].columns
    assert "state_main" not in result.interval.columns
    assert "mode" in result.log["sample"].columns
    assert result.truth["sample_truth"]["state_true"].iloc[-1] == "END"
    assert (result.interval_truth["state_true"] == "DRILL").all()
    assert result.interval[KEY].equals(result.interval_truth[KEY])


def test_sensor_delay_shifts_the_log_of_a_run() -> None:
    """A delayed channel shows the pressure drop of a void later along the hole."""
    void = {"type": "void", "center_m": [10.5, 10.5, 18.5], "radii_m": [1.5, 1.5, 0.5]}
    logs = []
    for delay in (0.0, 0.5):
        raw = time_raw(KIT_ROTARY, 2.5)
        raw["geology"]["features"] = [void]  # between 1.0 and 2.0 m
        raw["effects"] |= {"void": {"enabled": True}, "limits": {"enabled": True}}
        raw["equipment"][0]["sensors"] = {"delay_s": {"p_feed_A": delay}}
        logs.append(run(raw).interval)
    plain, delayed = logs
    low = 0.5 * plain["p_feed_A"].iloc[10]
    start = plain.index[plain["p_feed_A"] < low][0]
    start_delayed = delayed.index[delayed["p_feed_A"] < low][0]
    # 0.5 s at the feed speed limit (5 m/min) are about 4 cm: one interval of 5 cm.
    assert start_delayed == start + 1


def test_sensor_settings_need_the_time_domain_engine() -> None:
    for name, value in (
        ("installed", ["rpm"]),
        ("delay_s", {"rpm": 0.1}),
        ("noise_cv", {"rpm": 0.0}),
        ("range", {"rpm": [0.0, 100.0]}),
    ):
        raw = kit_raw(equipment=[{**copy.deepcopy(KIT_ROTARY), "sensors": {name: value}}])
        with pytest.raises(ValueError, match=rf"equipment\[0\]\.sensors\.{name}"):
            Scenario.model_validate(raw)


def test_unknown_channels_are_named() -> None:
    raw = time_raw(KIT_ROTARY, 0.5)
    raw["equipment"][0]["sensors"] = {"installed": ["rpm", "p_perc"]}
    with pytest.raises(ValueError, match=r"sensors\.installed.*p_perc"):
        Scenario.model_validate(raw)
    raw["equipment"][0]["sensors"] = {"tau_s": {"water_p": 0.1}}
    with pytest.raises(ValueError, match=r"sensors\.tau_s.*water_p"):
        Scenario.model_validate(raw)
    raw["equipment"][0]["sensors"] = {"range": {"rpm": [10.0, 5.0]}}
    with pytest.raises(ValueError, match="range.rpm"):
        Scenario.model_validate(raw)
