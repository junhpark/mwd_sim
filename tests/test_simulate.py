"""Tests for simulate_hole and run_scenario (docs/v0/PHASE1.md T5)."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pandas as pd
import pytest

from mwd_sim.config import Scenario
from mwd_sim.drilling.simulate import (
    TRUTH_COLUMNS,
    SimulationResult,
    mwd_columns,
    run_scenario,
)
from mwd_sim.geology.grid import RockSamples
from mwd_sim.rigs import PR_KEY, make_rig

from .conftest import PERCUSSIVE_RIG, ROTARY_RIG, uniform_raw

TWO_LAYERS: dict[str, Any] = {
    "units": {
        "soft": {"class": "soft", "ucs_mean_mpa": 40, "ucs_cv": 0.2, "abrasivity": 0.2},
        "hard": {"class": "hard", "ucs_mean_mpa": 170, "ucs_cv": 0.15, "abrasivity": 0.7},
    },
    "layering": {
        "ref_point_m": [10, 10],
        "sequence": [{"unit": "soft", "thickness_m": 7}, {"unit": "hard"}],
    },
    "ucs_field": {"corr_len_m": [5, 5, 1]},
}
FACE_PATTERN: dict[str, Any] = {
    "type": "face_parallel",
    "face_origin_m": [2.0, 10.5, 10.25],
    "width_m": 0.0,
    "height_m": 0.0,
    "n_horizontal": 1,
    "n_vertical": 1,
    "hole_length_m": 12.0,
    "azimuth_deg": 90,
}


def run(**updates: Any) -> SimulationResult:
    return run_scenario(Scenario.model_validate(uniform_raw(**updates)))


def two_layer_raw(**updates: Any) -> dict[str, Any]:
    raw = uniform_raw(**updates)
    raw["geology"]["units"] = copy.deepcopy(TWO_LAYERS["units"])
    raw["geology"]["layering"] = copy.deepcopy(TWO_LAYERS["layering"])
    raw["geology"]["ucs_field"] = copy.deepcopy(TWO_LAYERS["ucs_field"])
    return raw


def percussive_raw(**updates: Any) -> dict[str, Any]:
    raw = uniform_raw(**updates)
    raw["rigs"] = [copy.deepcopy(PERCUSSIVE_RIG)]
    raw["pattern"] = copy.deepcopy(FACE_PATTERN)
    raw["simulation"] = {"dz_sim_m": 0.01}
    raw["logging"] = {"interval_m": 0.02}
    return raw


# --------------------------------------------------------------- ideal response


@pytest.mark.parametrize("kind", ["rotary", "percussive"])
def test_log_equals_rig_response_when_all_effects_are_off(kind: str) -> None:
    raw = two_layer_raw() if kind == "rotary" else percussive_raw(rigs=None)
    if kind == "percussive":
        raw["rigs"] = [copy.deepcopy(PERCUSSIVE_RIG)]
        raw["geology"]["units"]["rock"]["ucs_cv"] = 0.2
    cfg = Scenario.model_validate(raw)
    result = run_scenario(cfg)
    rig = make_rig(cfg.equipment[0])
    hole = result.holes[0]
    dz = cfg.engine.dz_m
    k = cfg.samples_per_record(cfg.equipment[0])
    depth = (np.arange(round(hole.length_m / dz)) + 0.5) * dz
    rock = result.grid.sample(hole.points(depth), depth)
    response = rig.response(rock, rig.setpoints)
    assert len(result.mwd) == len(depth) // k
    for channel in rig.channels:
        expected = response[channel.key].reshape(-1, k).mean(axis=1) * channel.scale
        assert result.mwd[channel.column].to_numpy() == pytest.approx(expected, rel=1e-12)
    assert np.ptp(result.mwd["pr_m_per_min"]) > 0
    assert (result.mwd["event"] == "").all()
    assert result.truth["pr_true_m_per_min"].equals(result.mwd["pr_m_per_min"])
    assert (result.truth["wear_factor"] == 1.0).all()
    expected_ucs = rock.ucs_pa.reshape(-1, k).mean(axis=1) / 1e6
    assert result.truth["ucs_mpa"].to_numpy() == pytest.approx(expected_ucs)
    assert result.mwd["depth_m"].to_numpy() == pytest.approx(depth.reshape(-1, k).mean(axis=1))


def test_truth_specific_energy_matches_reference_value() -> None:
    result = run(geology={"units": {"rock": {"ucs_mean_mpa": 120}}})
    assert result.truth["se_mpa"].to_numpy() == pytest.approx(447, rel=0.01)
    assert result.mwd["pr_m_per_min"].to_numpy() == pytest.approx(0.228, rel=0.01)


# ---------------------------------------------------------------- rock response


def test_pr_changes_against_strength_across_a_layer_boundary() -> None:
    result = run_scenario(Scenario.model_validate(two_layer_raw()))
    mwd, truth = result.mwd, result.truth
    above = (mwd["depth_m"] < 6.5).to_numpy()
    below = (mwd["depth_m"] > 7.5).to_numpy()
    assert set(truth.loc[above, "unit_name"]) == {"soft"}
    assert set(truth.loc[below, "unit_name"]) == {"hard"}
    assert truth.loc[above, "ucs_mpa"].mean() < truth.loc[below, "ucs_mpa"].mean()
    assert mwd.loc[above, "pr_m_per_min"].mean() > 1.3 * mwd.loc[below, "pr_m_per_min"].mean()
    assert mwd.loc[above, "torque_nm"].mean() > mwd.loc[below, "torque_nm"].mean()


def test_fracture_zone_speeds_up_drilling() -> None:
    zone = {
        "type": "fracture_zone",
        "point_m": [10, 10, 10],
        "strike_deg": 0,
        "dip_deg": 0,
        "thickness_m": 2.0,
        "ucs_factor": 1.0,
        "fracture_index": 0.8,
    }
    off = run(geology={"features": [zone]})
    on = run(geology={"features": [zone]}, effects={"fracture": {"enabled": True}})
    inside = (on.truth["fracture_index"] == 0.8).to_numpy()
    assert inside.sum() == 20
    ratio = on.mwd["pr_m_per_min"].to_numpy() / off.mwd["pr_m_per_min"].to_numpy()
    assert ratio[inside] == pytest.approx(1.4)
    assert ratio[~inside] == pytest.approx(1.0)


def test_void_gives_max_feed_speed_and_low_feed_force() -> None:
    void = {"type": "void", "center_m": [10.5, 10.5, 12.0], "radii_m": [2, 2, 1.01]}
    result = run(
        geology={"features": [void]},
        effects={"void": {"enabled": True}, "bit_wear": {"enabled": True}},
    )
    mwd, truth = result.mwd, result.truth
    in_void = truth["is_void"].to_numpy()
    assert in_void.sum() == 20
    assert mwd.loc[in_void, "depth_m"].between(7.0, 9.0).all()
    assert mwd.loc[in_void, "pr_m_per_min"].to_numpy() == pytest.approx(5.0)
    assert mwd.loc[in_void, "feed_force_kn"].to_numpy() == pytest.approx(25.0)
    assert mwd.loc[~in_void, "feed_force_kn"].to_numpy() == pytest.approx(250.0)
    assert mwd.loc[in_void, "torque_nm"].max() < 0.2 * mwd.loc[~in_void, "torque_nm"].min()
    # The void does not wear the bit.
    wear = truth["wear_factor"].to_numpy()
    assert wear[in_void].min() == pytest.approx(wear[in_void].max(), abs=1e-4)


def test_void_feed_pressure_drops_for_percussive_rig() -> None:
    void = {"type": "void", "center_m": [8.0, 10.5, 10.25], "radii_m": [1.005, 2, 2]}
    raw = percussive_raw(geology={"features": [void]}, effects={"void": {"enabled": True}})
    result = run_scenario(Scenario.model_validate(raw))
    in_void = result.truth["is_void"].to_numpy()
    assert in_void.sum() == 100
    mwd = result.mwd
    assert mwd.loc[in_void, "pr_m_per_min"].to_numpy() == pytest.approx(6.0)
    assert mwd.loc[in_void, "feed_pressure_bar"].to_numpy() == pytest.approx(8.0)
    assert mwd.loc[in_void, "percussion_pressure_bar"].to_numpy() == pytest.approx(200.0)
    assert mwd.loc[~in_void, "feed_pressure_bar"].to_numpy() == pytest.approx(80.0)


# ---------------------------------------------------------------- wear and limits


def test_wear_lowers_pr_until_the_bit_is_replaced() -> None:
    result = run(
        pattern={"cols": 6},
        geology={"grid": {"size_m": [30, 20, 20]}, "layering": {"ref_point_m": [10, 10]}},
        effects={
            "bit_wear": {
                "enabled": True,
                "bit_life_m": 40,
                "bit_life_spread": 0.0,
                "wear_length_m": 30,
            }
        },
    )
    mwd = result.mwd
    by_hole = mwd.groupby("hole_id", sort=False).agg(
        pr=("pr_m_per_min", "mean"), bit_id=("bit_id", "first")
    )
    # 15 m holes, 40 m life: the bit is replaced after the third hole.
    assert by_hole["bit_id"].tolist() == [1, 1, 1, 2, 2, 2]
    pr = by_hole["pr"].to_numpy()
    assert pr[0] > pr[1] > pr[2]
    assert pr[3] == pytest.approx(pr[0])
    assert pr[3] > pr[2]
    first_hole = mwd[mwd["hole_id"] == "H001"]
    assert np.all(np.diff(first_hole["pr_m_per_min"]) < 0)
    wear = result.truth["wear_factor"].to_numpy()
    assert wear[0] == pytest.approx(1.0, abs=1e-3)
    assert wear.min() == pytest.approx(1 - 0.35 * (1 - np.exp(-0.5 * 45 / 30)), abs=1e-3)


def test_torque_never_exceeds_a_lowered_limit() -> None:
    free = run_scenario(Scenario.model_validate(two_layer_raw()))
    raw = two_layer_raw(effects={"limits": {"enabled": True}})
    raw["rigs"][0]["limits"] = {"torque_max_nm": 9000}
    limited = run_scenario(Scenario.model_validate(raw))
    assert free.mwd["torque_nm"].max() > 9500
    assert limited.mwd["torque_nm"].max() <= 9000 * (1 + 1e-9)
    capped = (free.mwd["torque_nm"] > 9000).to_numpy()
    assert capped.any() and not capped.all()
    assert (limited.mwd.loc[capped, "feed_force_kn"] < 250).all()
    assert limited.mwd.loc[~capped, "feed_force_kn"].to_numpy() == pytest.approx(250.0)
    assert (limited.mwd.loc[capped, "pr_m_per_min"] < free.mwd.loc[capped, "pr_m_per_min"]).all()


def test_feed_speed_limit_caps_pr() -> None:
    raw = percussive_raw(geology={"units": {"rock": {"ucs_mean_mpa": 40}}})
    raw["rigs"][0]["hammer"] = "dth"  # no joint losses along the hole
    free = run_scenario(Scenario.model_validate(raw))
    raw["effects"]["limits"] = {"enabled": True}
    capped = run_scenario(Scenario.model_validate(raw))
    assert free.mwd["pr_m_per_min"].to_numpy() == pytest.approx(7.4, rel=0.01)
    assert capped.mwd["pr_m_per_min"].to_numpy() == pytest.approx(6.0)


# ------------------------------------------------------ collar, rods, time, noise


def test_collar_ramps_controls_and_marks_event() -> None:
    result = run(effects={"collar": {"enabled": True, "length_m": 0.5}})
    mwd = result.mwd
    collar = mwd["event"] == "collar"
    assert collar.sum() == 5
    assert mwd.loc[collar, "depth_m"].max() < 0.5
    assert mwd["feed_force_kn"].iloc[0] == pytest.approx(250 * 0.55)
    assert mwd["rpm"].iloc[0] == pytest.approx(90 * 0.55)
    assert mwd.loc[~collar, "feed_force_kn"].to_numpy() == pytest.approx(250.0)
    assert np.all(np.diff(mwd.loc[collar, "pr_m_per_min"]) > 0)


def test_rod_change_stops_penetration_and_adds_time() -> None:
    raw = percussive_raw(effects={"rod_change": {"enabled": True, "time_s": 45.0}})
    raw["rigs"][0]["rod_length_m"] = 3.0
    with_rods = run_scenario(Scenario.model_validate(raw))
    raw["effects"]["rod_change"]["enabled"] = False
    without = run_scenario(Scenario.model_validate(raw))
    mwd = with_rods.mwd
    events = mwd[mwd["event"] == "rod_change"]
    # 12 m hole, 3 m rods: changes at 3, 6 and 9 m; three 0.01 m samples span two records.
    assert len(events) == 6
    assert events["depth_m"].to_numpy() == pytest.approx([3.01, 3.03, 6.01, 6.03, 9.01, 9.03])
    assert events["pr_m_per_min"].iloc[0] == 0.0
    assert np.isnan(with_rods.truth.loc[events.index[0], "se_mpa"])
    assert with_rods.truth["se_mpa"].notna().sum() == len(mwd) - 3
    drilling_time_lost = 3 * 3 * 0.01 / (without.mwd["pr_m_per_min"].iloc[0] / 60)
    assert mwd["time_s"].iloc[-1] - without.mwd["time_s"].iloc[-1] == pytest.approx(
        3 * 45.0 - drilling_time_lost, rel=0.02
    )
    # Each joint costs 4% of the delivered energy (eq. P2).
    pr = without.mwd.set_index(without.mwd["depth_m"].round(2))["pr_m_per_min"]
    assert pr[4.01] / pr[1.01] == pytest.approx(0.96)
    assert pr[10.01] / pr[1.01] == pytest.approx(0.96**3)


def test_dth_and_single_pass_rotary_have_no_rod_changes() -> None:
    raw = percussive_raw(effects={"rod_change": {"enabled": True}})
    raw["rigs"][0].update({"hammer": "dth", "rod_length_m": 3.0})
    assert (run_scenario(Scenario.model_validate(raw)).mwd["event"] == "").all()
    assert (run(effects={"rod_change": {"enabled": True}}).mwd["event"] == "").all()
    multi_pass = run(
        effects={"rod_change": {"enabled": True}}, rigs=[{**ROTARY_RIG, "rod_length_m": 7.0}]
    )
    assert (multi_pass.mwd["event"] == "rod_change").sum() == 2


def test_time_increases_monotonically_per_rig(bench_raw: dict[str, Any]) -> None:
    result = run_scenario(Scenario.model_validate(bench_raw))
    for _, rows in result.mwd.groupby("rig_id"):
        assert np.all(np.diff(rows["time_s"]) > 0)
    first = result.mwd.groupby("rig_id")["time_s"].min()
    assert (first < 600).all()


def test_time_follows_depth_over_pr_and_move_time() -> None:
    result = run(pattern={"cols": 2}, logging={"move_time_s": 100.0})
    mwd = result.mwd
    pr_m_per_s = mwd["pr_m_per_min"].iloc[0] / 60
    first, second = mwd[mwd["hole_id"] == "H001"], mwd[mwd["hole_id"] == "H002"]
    assert first["time_s"].iloc[0] == pytest.approx(0.1 / pr_m_per_s)
    assert first["time_s"].iloc[-1] == pytest.approx(15.0 / pr_m_per_s)
    assert second["time_s"].iloc[0] == pytest.approx(15.1 / pr_m_per_s + 100.0)


def test_sensor_noise_keeps_truth_and_scatters_measurements() -> None:
    result = run(
        pattern={"cols": 4, "rows": 4},
        effects={"sensor_noise": {"enabled": True, "p_dropout": 0.0, "p_spike": 0.0}},
        rigs=[{**ROTARY_RIG, "sensor_gain": {"torque_nm": 1.1}}],
    )
    mwd, truth = result.mwd, result.truth
    log_ratio = np.log(mwd["pr_m_per_min"] / truth["pr_true_m_per_min"])
    assert log_ratio.std() == pytest.approx(0.05, rel=0.05)
    assert truth["pr_true_m_per_min"].nunique() == 1
    clean_torque = run()
    assert np.median(mwd["torque_nm"]) == pytest.approx(
        1.1 * clean_torque.mwd["torque_nm"].iloc[0], rel=0.01
    )


def test_dropout_and_spike_events_are_marked() -> None:
    result = run(
        pattern={"cols": 4, "rows": 4},
        effects={"sensor_noise": {"enabled": True, "p_dropout": 0.01, "p_spike": 0.01}},
    )
    mwd = result.mwd
    channels = ["pr_m_per_min", "feed_force_kn", "rpm", "torque_nm", "air_pressure_bar"]
    has_zero = (mwd[channels] == 0).any(axis=1)
    assert has_zero.sum() > 20
    assert (mwd.loc[has_zero, "event"] == "dropout").all()
    assert (mwd["event"] == "dropout").sum() == has_zero.sum()
    spikes = mwd[mwd["event"] == "spike"]
    assert len(spikes) > 20
    reference = mwd[channels].median()
    assert ((spikes[channels] / reference).max(axis=1) > 5).all()
    assert np.isfinite(mwd[channels].to_numpy()).all() and (mwd[channels] >= 0).all().all()


# ------------------------------------------------------------- whole scenarios


def test_same_seed_same_result_and_different_seed_differs(bench_raw: dict[str, Any]) -> None:
    cfg = Scenario.model_validate(bench_raw)
    a, b = run_scenario(cfg), run_scenario(cfg)
    c = run_scenario(cfg.with_seed(cfg.seed + 1))
    pd.testing.assert_frame_equal(a.mwd, b.mwd)
    pd.testing.assert_frame_equal(a.truth, b.truth)
    assert np.array_equal(a.grid.ucs_pa, b.grid.ucs_pa)
    assert not np.array_equal(a.grid.ucs_pa, c.grid.ucs_pa)
    assert not np.allclose(a.mwd["pr_m_per_min"], c.mwd["pr_m_per_min"])


def test_separate_seeds_change_only_their_own_part(bench_raw: dict[str, Any]) -> None:
    bench_raw["pattern"].update(rows=2, cols=4)
    raw = Scenario.model_validate(bench_raw).to_dict()
    base = run_scenario(Scenario.model_validate(raw))
    raw["seeds"] = {"geology": 42, "operation": 1, "sensor": 42}
    other_operation = run_scenario(Scenario.model_validate(raw))
    raw["seeds"] = {"geology": 42, "operation": 42, "sensor": 1}
    other_sensor = run_scenario(Scenario.model_validate(raw))
    raw["seeds"] = {"geology": 1, "operation": 42, "sensor": 42}
    other_geology = run_scenario(Scenario.model_validate(raw))

    # Same geology seed, different operation seed: same rock field, different log.
    assert np.array_equal(base.grid.ucs_pa, other_operation.grid.ucs_pa)
    assert np.array_equal(base.grid.unit_id, other_operation.grid.unit_id)
    pd.testing.assert_series_equal(base.truth["ucs_mpa"], other_operation.truth["ucs_mpa"])
    assert not base.truth["pr_true_m_per_min"].equals(other_operation.truth["pr_true_m_per_min"])
    assert not base.mwd["pr_m_per_min"].equals(other_operation.mwd["pr_m_per_min"])
    # The sensor seed changes the measurements but not what the bit did.
    pd.testing.assert_frame_equal(base.truth, other_sensor.truth)
    assert not base.mwd["pr_m_per_min"].equals(other_sensor.mwd["pr_m_per_min"])
    # The geology seed changes the rock.
    assert not np.array_equal(base.grid.ucs_pa, other_geology.grid.ucs_pa)


def test_geology_and_earlier_holes_do_not_depend_on_hole_count(bench_raw: dict[str, Any]) -> None:
    full = run_scenario(Scenario.model_validate(bench_raw))
    bench_raw["pattern"].update({"rows": 1, "assignment": "by_block"})
    fewer = run_scenario(Scenario.model_validate(bench_raw))
    assert np.array_equal(full.grid.ucs_pa, fewer.grid.ucs_pa)
    assert np.array_equal(full.grid.unit_id, fewer.grid.unit_id)
    first = full.mwd[full.mwd["hole_id"] == "H001"].reset_index(drop=True)
    first_fewer = fewer.mwd[fewer.mwd["hole_id"] == "H001"].reset_index(drop=True)
    pd.testing.assert_frame_equal(first, first_fewer)


def test_bench_scenario_output_shape_and_ranges(bench_raw: dict[str, Any]) -> None:
    result = run_scenario(Scenario.model_validate(bench_raw))
    mwd, truth = result.mwd, result.truth
    assert len(result.holes) == 96
    assert len(mwd) == len(truth) == 96 * 150
    assert list(mwd.columns) == mwd_columns({"rotary"})
    assert list(truth.columns) == list(TRUTH_COLUMNS)
    assert mwd["record_id"].tolist() == list(range(len(mwd)))
    assert truth["record_id"].equals(mwd["record_id"])
    assert set(mwd["rig_id"]) == {"R1", "R2"}
    assert set(mwd["event"]) <= {"", "collar", "rod_change", "dropout", "spike"}
    in_void = truth["is_void"]
    assert in_void.sum() == 20
    assert set(mwd.loc[in_void, "hole_id"]) == {"H021"}
    assert (truth.loc[in_void, "pr_true_m_per_min"] == 5.0).all()
    steady = (mwd["event"] == "") & ~in_void
    assert mwd.loc[steady, "pr_m_per_min"].between(0.03, 1.0).all()
    assert mwd.loc[steady, "torque_nm"].between(2000, 15000 * 1.5).all()
    assert truth["pr_true_m_per_min"].between(0.0, 5.0).all()
    assert truth["wear_factor"].between(0.65, 1.0).all()
    assert mwd["bit_id"].max() >= 2
    by_unit = truth.groupby("unit_name")["pr_true_m_per_min"].mean()
    assert by_unit["soft"] > by_unit["medium"] > by_unit["hard"]
    numeric = mwd.select_dtypes("number").to_numpy()
    assert np.isfinite(numeric).all() and (numeric >= 0).all()


def test_drift_scenario_output_shape_and_ranges(drift_raw: dict[str, Any]) -> None:
    result = run_scenario(Scenario.model_validate(drift_raw))
    mwd, truth = result.mwd, result.truth
    assert len(mwd) == len(truth) == 42 * 200
    assert list(mwd.columns) == mwd_columns({"percussive"})
    assert truth["pr_true_m_per_min"].max() <= 6.0 + 1e-9
    by_unit = truth.groupby("unit_name")["pr_true_m_per_min"].mean()
    assert by_unit["soft"] > by_unit["medium"] > by_unit["hard"]
    numeric = mwd.select_dtypes("number").to_numpy()
    assert np.isfinite(numeric).all() and (numeric >= 0).all()


def test_mixed_rig_kinds_leave_other_columns_empty() -> None:
    result = run(
        rigs=[copy.deepcopy(ROTARY_RIG), copy.deepcopy(PERCUSSIVE_RIG)],
        pattern={"cols": 2, "hole_length_m": 3.0, "assignment": "round_robin"},
        simulation={"dz_sim_m": 0.02},
        logging={"interval_m": None},
    )
    mwd = result.mwd
    assert list(mwd.columns) == mwd_columns({"rotary", "percussive"})
    rotary, percussive = mwd[mwd["rig_id"] == "R1"], mwd[mwd["rig_id"] == "J1"]
    assert len(rotary) == 30 and len(percussive) == 150
    assert rotary["torque_nm"].notna().all() and rotary["feed_pressure_bar"].isna().all()
    assert percussive["feed_pressure_bar"].notna().all() and percussive["torque_nm"].isna().all()
    assert mwd["pr_m_per_min"].notna().all()


def test_hole_outside_grid_fails_before_simulation() -> None:
    with pytest.raises(ValueError, match="outside the rock grid"):
        run(pattern={"hole_length_m": 25.0})


def test_rig_response_used_by_simulation_is_not_mutated() -> None:
    cfg = Scenario.model_validate(uniform_raw())
    rig = make_rig(cfg.equipment[0])
    rock = RockSamples(
        depth_m=np.array([0.5]),
        unit_id=np.array([0]),
        ucs_pa=np.array([100e6]),
        abrasivity=np.array([0.5]),
        fracture_index=np.array([0.0]),
        is_void=np.array([False]),
    )
    before = rig.response(rock, rig.setpoints)[PR_KEY].copy()
    run_scenario(cfg)
    assert np.array_equal(rig.response(rock, rig.setpoints)[PR_KEY], before)
