"""Unit tests for controls, effects and logging helpers."""

from __future__ import annotations

import numpy as np
import pytest

from mwd_sim.config import BitWearConfig, EffectsConfig, Scenario, SensorNoiseConfig
from mwd_sim.engine import effects as fx
from mwd_sim.engine.controls import (
    collar_ramp,
    control_names,
    draw_operator_factors,
    generate_controls,
    ou_deviation,
)
from mwd_sim.engine.quasi_static import ConfigState, _replace_bit
from mwd_sim.measurement.logger import (
    RecordGroups,
    elapsed_time_s,
    interval_rate_m_s,
    step_time_s,
)
from mwd_sim.measurement.sensors import apply_sensor
from mwd_sim.mechanics.axial import rod_count, rod_joints

from .conftest import uniform_raw

ROTARY_SETPOINTS = {"feed_force_n": 250e3, "rot_speed_rad_s": 3 * np.pi}

# --------------------------------------------------------------------------- controls


def test_ou_deviation_is_stationary_with_expected_spread() -> None:
    theta, sigma, dz = 1.0, 0.05, 0.02
    path = ou_deviation(400_000, dz, theta, sigma, np.random.default_rng(0))
    a = 1 - theta * dz
    expected_std = sigma * np.sqrt(dz / (1 - a * a))
    assert path.mean() == pytest.approx(0.0, abs=0.003)
    assert path.std() == pytest.approx(expected_std, rel=0.05)
    assert path[:2000].std() == pytest.approx(path[-2000:].std(), rel=0.6)
    assert np.corrcoef(path[:-1], path[1:])[0, 1] == pytest.approx(a, abs=0.002)


def test_ou_deviation_rejects_unstable_step() -> None:
    with pytest.raises(ValueError, match="theta_per_m"):
        ou_deviation(10, 1.0, 3.0, 0.05, np.random.default_rng(0))


def test_collar_ramp() -> None:
    ramp = collar_ramp(np.array([0.0, 0.25, 0.5, 2.0]), 0.5, 0.5)
    assert ramp == pytest.approx([0.5, 0.75, 1.0, 1.0])


def test_controls_equal_setpoints_when_effects_are_off() -> None:
    depth = (np.arange(100) + 0.5) * 0.02
    controls = generate_controls(
        ROTARY_SETPOINTS, depth, 0.02, EffectsConfig.all_disabled(), np.random.default_rng(0)
    )
    assert list(controls) == ["feed_force_n", "rot_speed_rad_s"]
    assert np.all(controls["feed_force_n"] == 250e3)
    assert controls["rot_speed_rad_s"] == pytest.approx(np.full(100, 3 * np.pi))


def test_controls_vary_around_operator_mean_and_ramp_up_at_collar() -> None:
    depth = (np.arange(50_000) + 0.5) * 0.02
    effects = EffectsConfig()
    factors = {"feed_force_n": 1.1, "rot_speed_rad_s": 0.9}
    controls = generate_controls(
        ROTARY_SETPOINTS, depth, 0.02, effects, np.random.default_rng(0), factors
    )
    force = controls["feed_force_n"]
    assert force[100:].mean() == pytest.approx(1.1 * 250e3, rel=0.01)
    assert force[100:].std() == pytest.approx(0.05 * 250e3 / np.sqrt(2), rel=0.1)
    assert controls["rot_speed_rad_s"][100:].mean() == pytest.approx(0.9 * 3 * np.pi, rel=0.01)
    # First sample is at about half of the setpoint.
    assert force[0] == pytest.approx(0.5 * 1.1 * 250e3, rel=0.2)


def test_control_names_keep_the_phase_1_draw_order() -> None:
    force = {"feed_force_n": 1.0, "rot_speed_rad_s": 1.0}
    assert control_names("ROTARY", force) == ("feed_force_n", "rot_speed_rad_s")
    pressure = {"feed_pressure_pa": 1.0, "percussion_pressure_pa": 1.0}
    assert control_names("TH", pressure) == ("percussion_pressure_pa", "feed_pressure_pa")
    with_speed = {**pressure, "rot_speed_rad_s": 1.0}
    assert control_names("DTH", with_speed) == (
        "percussion_pressure_pa",
        "feed_pressure_pa",
        "rot_speed_rad_s",
    )


def test_operator_factors_are_reproducible_and_near_one() -> None:
    a = draw_operator_factors(0.03, np.random.default_rng(3))
    b = draw_operator_factors(0.03, np.random.default_rng(3))
    assert a == b
    assert all(0.85 < v < 1.15 for v in a.values())
    assert set(draw_operator_factors(0.0, np.random.default_rng(3)).values()) == {1.0}


# ---------------------------------------------------------------------------- effects


def test_fracture_factor() -> None:
    assert fx.fracture_pr_factor(np.array([0.0, 0.5, 1.0]), 0.5) == pytest.approx([1.0, 1.25, 1.5])


def test_wear_factor_follows_e1() -> None:
    k = fx.wear_factor(np.array([0.0, 300.0, 1e9]), 0.35, 300.0)
    assert k == pytest.approx([1.0, 1 - 0.35 * (1 - np.exp(-1)), 0.65])


def test_abrasive_metres_accumulate_and_skip_voids() -> None:
    abrasivity = np.array([0.5, 0.5, 0.2, 0.2])
    skip = np.array([False, True, False, False])
    total = fx.abrasive_metres(abrasivity, 2.0, start_m=10.0, skip=skip)
    assert total == pytest.approx([10.0, 11.0, 11.0, 11.4, 11.8])


def test_a_new_bit_starts_a_new_run_without_wear() -> None:
    wear = {"enabled": True, "bit_life_m": 100, "bit_life_spread": 0.2}
    cfg = Scenario.model_validate(uniform_raw(effects={"bit_wear": wear}))
    rng = np.random.default_rng(0)
    state = ConfigState(
        config_id="R1", bit_drilled_m=105.0, bit_abrasive_m=40.0, wear_w=0.3, eta_wear=0.7
    )
    state.clock_s = 500.0
    assert state.run_id == "R1-B01"
    _replace_bit(state, cfg, rng)
    assert state.run_id == "R1-B02"
    assert (state.bit_drilled_m, state.bit_abrasive_m, state.wear_w, state.eta_wear) == (
        0.0,
        0.0,
        0.0,
        1.0,
    )
    assert state.run_t_start_s == 500.0 and state.run_hole_first is None
    assert 80.0 <= state.bit_life_m <= 120.0
    lives = [fx.draw_bit_life_m(BitWearConfig(**wear), rng) for _ in range(200)]
    assert min(lives) >= 80.0 and max(lives) <= 120.0 and max(lives) - min(lives) > 30.0


def test_rod_joints_and_rod_change_mask() -> None:
    depth = (np.arange(20) + 0.5) * 0.5  # 0.25 ... 9.75
    joints = rod_joints(depth, None, 3.0)
    assert joints.tolist() == [0] * 6 + [1] * 6 + [2] * 6 + [3] * 2
    assert np.array_equal(rod_count(depth, None, 3.0), 1 + joints)
    mask, starts = fx.rod_change_mask(joints, 3)
    assert np.flatnonzero(starts).tolist() == [6, 12, 18]
    assert np.flatnonzero(mask).tolist() == [6, 7, 8, 12, 13, 14, 18, 19]
    no_mask, starts = fx.rod_change_mask(joints, 0)
    assert not no_mask.any() and np.flatnonzero(starts).tolist() == [6, 12, 18]


def test_first_rod_length_and_single_pass() -> None:
    depth = np.array([0.5, 1.9, 2.0, 4.9, 5.0, 8.1])
    # First rod reaches 2 m, then a rod every 3 m.
    assert rod_joints(depth, 2.0, 3.0).tolist() == [0, 0, 1, 1, 2, 3]
    assert rod_count(depth, 2.0, 3.0).tolist() == [1, 1, 2, 2, 3, 4]
    assert rod_joints(depth, None, None).tolist() == [0] * 6
    assert rod_count(depth, None, None).tolist() == [1] * 6


def test_sensor_noise_statistics_and_gain() -> None:
    cfg = SensorNoiseConfig(noise_cv=0.05, p_dropout=0.0, p_spike=0.0)
    values = {"a": np.full(100_000, 10.0), "b": np.full(100_000, 10.0)}
    out = apply_sensor(
        values, {"b": 1.08}, {"b": np.full(100_000, 3.0)}, cfg, np.random.default_rng(0)
    )
    assert np.log(out.values["a"] / 10.0).std() == pytest.approx(0.05, rel=0.02)
    assert np.log(out.values["b"] / 10.8).std() == pytest.approx(0.15, rel=0.02)
    assert np.median(out.values["b"]) == pytest.approx(10.8, rel=0.01)
    assert not out.dropout_any.any() and not out.spike_any.any()


def test_sensor_dropouts_are_blank_and_spikes_keep_their_value() -> None:
    cfg = SensorNoiseConfig(noise_cv=0.0, p_dropout=0.02, p_spike=0.01)
    n = 200_000
    out = apply_sensor({"a": np.full(n, 5.0)}, {}, {}, cfg, np.random.default_rng(0))
    a = out.values["a"]
    dropout, spike = out.dropout["a"], out.spike["a"]
    assert np.isnan(a).mean() == pytest.approx(0.02, rel=0.1)
    assert spike.mean() == pytest.approx(0.01 * 0.98, rel=0.1)
    assert np.array_equal(np.isnan(a), dropout)
    assert np.array_equal(out.dropout_any, dropout)
    spiked = a[spike]
    assert spiked.min() >= 50.0 and spiked.max() <= 500.0
    assert np.all(a[~spike & ~dropout] == 5.0)


# ---------------------------------------------------------------------------- logging


def test_record_groups_with_partial_last_group() -> None:
    groups = RecordGroups.build(12, 5)
    assert groups.starts.tolist() == [0, 5, 10]
    assert groups.counts.tolist() == [5, 5, 2]
    assert groups.last.tolist() == [4, 9, 11]
    values = np.arange(12.0)
    assert groups.mean(values) == pytest.approx([2.0, 7.0, 10.5])
    flags = values >= 8
    assert groups.any(flags).tolist() == [False, True, True]
    assert groups.majority(flags).tolist() == [False, False, True]


def test_record_groups_nanmean_and_mode() -> None:
    groups = RecordGroups.build(6, 3)
    values = np.array([1.0, np.nan, 3.0, np.nan, np.nan, np.nan])
    result = groups.nanmean(values)
    assert result[0] == pytest.approx(2.0)
    assert np.isnan(result[1])
    labels = np.array([0, 2, 2, 1, 1, 0])
    assert groups.mode(labels, 3).tolist() == [2, 1]


def test_elapsed_time() -> None:
    pr = np.array([0.01, 0.02, 0.0, 0.02])
    pause = np.array([0.0, 0.0, 30.0, 0.0])
    assert elapsed_time_s(pr, 0.02) == pytest.approx([2.0, 3.0, 3.0, 4.0])
    assert elapsed_time_s(pr, 0.02, pause) == pytest.approx([2.0, 3.0, 33.0, 34.0])


def test_interval_rate_is_length_over_time() -> None:
    """docs/PHYSICS.md §13, L1: 5 cm in 1 s, then 5 cm in 4 s."""
    dt = step_time_s(np.array([0.05, 0.0125]), 0.05)
    assert dt == pytest.approx([1.0, 4.0])
    groups = RecordGroups.build(2, 2)
    rate = interval_rate_m_s(groups.sum(np.full(2, 0.05)), groups.sum(dt))
    assert rate == pytest.approx([0.02])
    assert rate[0] != pytest.approx(0.03125)  # the plain mean of the two speeds
    # With a 5 s stop the overall production rate is 0.01 m/s.
    assert interval_rate_m_s(np.array([0.1]), np.array([10.0])) == pytest.approx([0.01])
    # No new length: the rate is zero, not blank.
    assert interval_rate_m_s(np.array([0.0]), np.array([0.0])).tolist() == [0.0]
