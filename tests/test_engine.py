"""Tests for the quasi-static engine: one hole and whole scenarios.

Ported from the Phase 1 tests of ``simulate_hole`` and ``run_scenario``. The checks
read the tables of the data contract; ``field_view`` shows them in the field units of
Phase 1.
"""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pandas as pd
import pytest

from mwd_sim import units
from mwd_sim.config import Scenario, SimpleV0Percussive
from mwd_sim.contract import tables
from mwd_sim.engine.quasi_static import RunResult, run_scenario
from mwd_sim.geology.grid import RockSamples
from mwd_sim.interaction import BitLoad, ToolState, make_model
from mwd_sim.interaction import simple_v0 as v0

from .conftest import PERCUSSIVE_RIG, ROTARY_RIG, field_view, uniform_raw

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


def run(**updates: Any) -> RunResult:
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


def events(result: RunResult, kind: str) -> pd.DataFrame:
    table = result.log["event"]
    return table[table["type"] == kind]


def truth_events(result: RunResult, kind: str) -> pd.DataFrame:
    table = result.truth["event_truth"]
    return table[table["type"] == kind]


def test_rotary_log_equals_model_response_when_all_effects_are_off() -> None:
    cfg = Scenario.model_validate(two_layer_raw())
    result = run_scenario(cfg)
    rig = cfg.rig_configs()[0]
    hole = result.holes[0]
    dz, k = cfg.engine.dz_m, cfg.samples_per_record(cfg.equipment[0])
    depth = (np.arange(round(hole.length_m / dz)) + 0.5) * dz
    rock = result.grid.sample(hole.points(depth), depth)
    model = make_model(rig, cfg)
    load = BitLoad(wob_n=np.full(len(depth), 250e3), rot_speed_rad_s=units.rpm_to_rad_s(90.0))
    tool = ToolState(bit_d_m=rig.bit_d_m)
    response = model.respond(rock, load, tool)
    air = model.aux_channels(rock, load, tool, {})["air_p"]  # type: ignore[attr-defined]

    def mean(values: np.ndarray) -> np.ndarray:
        return np.asarray(values).reshape(-1, k).mean(axis=1)

    log, truth = result.interval, result.interval_truth
    assert len(log) == len(depth) // k
    # The rock is uniform within an interval, so eq. L1 equals the mean of the steps.
    assert log["rop_m_s"].to_numpy() == pytest.approx(mean(response.rop_m_s), rel=1e-9)
    assert log["wob_N"].to_numpy() == pytest.approx(250e3, rel=1e-9)
    assert log["torque_bit_Nm"].to_numpy() == pytest.approx(mean(response.torque_req_nm), rel=1e-9)
    assert log["rpm"].to_numpy() == pytest.approx(90.0)
    assert log["air_p"].to_numpy() == pytest.approx(mean(air), rel=1e-12)
    assert np.ptp(log["rop_m_s"]) > 0
    assert result.log["event"]["type"].tolist() == ["end"]
    assert (log["quality"] == 0).all()
    assert truth["rop_true_m_s"].equals(log["rop_m_s"])
    assert truth["wob_true_N"].to_numpy() == pytest.approx(250e3)
    assert (truth["eta_wear"] == 1.0).all()
    assert truth["ucs_MPa"].to_numpy() == pytest.approx(mean(rock.ucs_pa) / 1e6)
    assert log["from_md_m"].to_numpy() == pytest.approx(mean(depth) - 0.05)
    assert log["to_md_m"].to_numpy() == pytest.approx(mean(depth) + 0.05)
    assert log["new_length_m"].to_numpy() == pytest.approx(0.1)
    xyz = hole.points(mean(depth))
    assert log[["e_m", "n_m", "u_m"]].to_numpy() == pytest.approx(xyz)


def test_percussive_log_equals_model_response_when_all_effects_are_off() -> None:
    raw = percussive_raw()
    raw["geology"]["units"]["rock"]["ucs_cv"] = 0.2
    cfg = Scenario.model_validate(raw)
    result = run_scenario(cfg)
    rig = cfg.rig_configs()[0]
    hole = result.holes[0]
    dz, k = cfg.engine.dz_m, cfg.samples_per_record(cfg.equipment[0])
    depth = (np.arange(round(hole.length_m / dz)) + 0.5) * dz
    rock = result.grid.sample(hole.points(depth), depth)
    c = SimpleV0Percussive()
    p_perc, p_feed = np.full(len(depth), 200e5), np.full(len(depth), 80e5)
    n_joint = np.floor(depth / 3.66)
    eta_transfer, eta_contact = v0.joint_transfer(n_joint, c), v0.feed_match(p_feed, p_perc, c)
    load = BitLoad(
        wob_n=np.nan,
        rot_speed_rad_s=0.0,
        impact_energy_j=v0.blow_energy_j(p_perc, c) * eta_transfer * eta_contact,
        impact_freq_hz=v0.blow_freq_hz(p_perc, c),
    )
    model = make_model(rig, cfg)
    tool = ToolState(bit_d_m=rig.bit_d_m)
    rop = np.asarray(model.respond(rock, load, tool).rop_m_s)
    aux = model.aux_channels(rock, load, tool, {"feed_pressure_pa": p_feed})  # type: ignore[attr-defined]

    def mean(values: np.ndarray) -> np.ndarray:
        return np.asarray(values).reshape(-1, k).mean(axis=1)

    log, truth = result.interval, result.interval_truth
    harmonic = k / (1.0 / rop).reshape(-1, k).sum(axis=1)  # eq. L1 for equal steps
    assert log["rop_m_s"].to_numpy() == pytest.approx(harmonic, rel=1e-9)
    assert log["p_perc"].to_numpy() == pytest.approx(200e5)
    assert log["p_feed_A"].to_numpy() == pytest.approx(80e5)
    assert log["p_rot_in"].to_numpy() == pytest.approx(mean(aux["p_rot_in"]), rel=1e-12)
    assert log["p_damp"].to_numpy() == pytest.approx(mean(aux["p_damp"]), rel=1e-12)
    assert np.ptp(log["rop_m_s"]) > 0
    # The model has neither a bit force nor a bit torque: nothing is derived or invented.
    assert log[["wob_N", "torque_bit_Nm", "se_MPa"]].isna().all().all()
    assert truth[["wob_true_N", "torque_bit_true_Nm"]].isna().all().all()
    assert truth["e_abs_J"].to_numpy() == pytest.approx(mean(load.impact_energy_j))
    assert truth["eta_transfer"].to_numpy() == pytest.approx(mean(eta_transfer))
    assert truth["eta_contact"].to_numpy() == pytest.approx(mean(eta_contact))
    # Delivered energy per volume equals k_se times the strength (eqs. P1 to P3).
    assert truth["se_true_MPa"].to_numpy() == pytest.approx(
        1.6 * k / (1.0 / rock.ucs_pa).reshape(-1, k).sum(axis=1) / 1e6, rel=1e-6
    )


def test_specific_energy_matches_reference_value() -> None:
    result = run(geology={"units": {"rock": {"ucs_mean_mpa": 120}}})
    assert result.interval_truth["se_true_MPa"].to_numpy() == pytest.approx(447, rel=0.01)
    assert result.interval["rop_m_s"].to_numpy() * 60 == pytest.approx(0.228, rel=0.01)
    # Without noise and with calibration, the specific energy derived from the measured
    # channels equals the true one.
    assert result.interval["se_MPa"].to_numpy() == pytest.approx(
        result.interval_truth["se_true_MPa"].to_numpy(), rel=1e-9
    )


# ---------------------------------------------------------------- rock response


def test_pr_changes_against_strength_across_a_layer_boundary() -> None:
    result = run_scenario(Scenario.model_validate(two_layer_raw()))
    view = field_view(result)
    above = (view["depth_m"] < 6.5).to_numpy()
    below = (view["depth_m"] > 7.5).to_numpy()
    assert set(view.loc[above, "unit_name"]) == {"soft"}
    assert set(view.loc[below, "unit_name"]) == {"hard"}
    assert view.loc[above, "ucs_mpa"].mean() < view.loc[below, "ucs_mpa"].mean()
    assert view.loc[above, "pr_m_per_min"].mean() > 1.3 * view.loc[below, "pr_m_per_min"].mean()
    assert view.loc[above, "torque_nm"].mean() > view.loc[below, "torque_nm"].mean()
    boundary = truth_events(result, "unit_boundary")
    assert boundary["cause"].tolist() == ["soft>hard"]
    assert boundary["md_start_m"].iloc[0] == pytest.approx(7.0)
    # The boundary is known to the simulator only.
    assert set(result.log["event"]["type"]) == {"end"}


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
    off = field_view(run(geology={"features": [zone]}))
    on = field_view(run(geology={"features": [zone]}, effects={"fracture": {"enabled": True}}))
    inside = (on["fracture_index"] == 0.8).to_numpy()
    assert inside.sum() == 20
    ratio = on["pr_m_per_min"].to_numpy() / off["pr_m_per_min"].to_numpy()
    assert ratio[inside] == pytest.approx(1.4)
    assert ratio[~inside] == pytest.approx(1.0)


def test_void_gives_max_feed_speed_and_low_feed_force() -> None:
    void = {"type": "void", "center_m": [10.5, 10.5, 12.0], "radii_m": [2, 2, 1.01]}
    result = run(
        geology={"features": [void]},
        effects={"void": {"enabled": True}, "bit_wear": {"enabled": True}},
    )
    view = field_view(result)
    in_void = view["is_void"].to_numpy()
    assert in_void.sum() == 20
    assert view.loc[in_void, "depth_m"].between(7.0, 9.0).all()
    assert view.loc[in_void, "pr_m_per_min"].to_numpy() == pytest.approx(5.0)
    assert view.loc[in_void, "feed_force_kn"].to_numpy() == pytest.approx(25.0)
    assert view.loc[~in_void, "feed_force_kn"].to_numpy() == pytest.approx(250.0)
    assert view.loc[in_void, "torque_nm"].max() < 0.2 * view.loc[~in_void, "torque_nm"].min()
    assert result.interval_truth.loc[in_void, "wob_true_N"].to_numpy() == pytest.approx(25e3)
    # The void does not wear the bit.
    wear = view["wear_factor"].to_numpy()
    assert wear[in_void].min() == pytest.approx(wear[in_void].max(), abs=1e-4)
    # The void is in the truth events, not in the controller events.
    void_event = truth_events(result, "void")
    assert void_event[["md_start_m", "md_end_m"]].to_numpy().ravel() == pytest.approx([7.0, 9.0])
    assert set(result.log["event"]["type"]) == {"end"}


def test_void_feed_pressure_drops_for_percussive_rig() -> None:
    void = {"type": "void", "center_m": [8.0, 10.5, 10.25], "radii_m": [1.005, 2, 2]}
    raw = percussive_raw(geology={"features": [void]}, effects={"void": {"enabled": True}})
    view = field_view(run_scenario(Scenario.model_validate(raw)))
    in_void = view["is_void"].to_numpy()
    assert in_void.sum() == 100
    assert view.loc[in_void, "pr_m_per_min"].to_numpy() == pytest.approx(6.0)
    assert view.loc[in_void, "feed_pressure_bar"].to_numpy() == pytest.approx(8.0)
    assert view.loc[in_void, "percussion_pressure_bar"].to_numpy() == pytest.approx(200.0)
    assert view.loc[~in_void, "feed_pressure_bar"].to_numpy() == pytest.approx(80.0)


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
    view = field_view(result)
    by_hole = view.groupby("hole_id", sort=False).agg(
        pr=("pr_m_per_min", "mean"), run_id=("run_id", "first")
    )
    # 15 m holes, 40 m life: the bit is replaced after the third hole.
    assert by_hole["run_id"].tolist() == ["R1-B01"] * 3 + ["R1-B02"] * 3
    pr = by_hole["pr"].to_numpy()
    assert pr[0] > pr[1] > pr[2]
    assert pr[3] == pytest.approx(pr[0])
    assert pr[3] > pr[2]
    first_hole = view[view["hole_id"] == "H001"]
    assert np.all(np.diff(first_hole["pr_m_per_min"]) < 0)
    wear = view["wear_factor"].to_numpy()
    worn = 1 - 0.35 * (1 - np.exp(-0.5 * 45 / 30))
    assert wear[0] == pytest.approx(1.0, abs=1e-3)
    assert wear.min() == pytest.approx(worn, abs=1e-3)

    runs, run_truth = result.log["tool_run"], result.truth["tool_truth"]
    assert runs["run_id"].tolist() == ["R1-B01", "R1-B02"]
    assert runs["hole_first"].tolist() == ["H001", "H004"]
    assert runs["hole_last"].tolist() == ["H003", "H006"]
    assert runs["drilled_m"].tolist() == pytest.approx([45.0, 45.0])
    # The second bit is past its life after the last hole, so it is taken off as well.
    assert runs["change_reason"].tolist() == ["worn", "worn"]
    assert runs["t_start_s"].iloc[1] == pytest.approx(runs["t_end_s"].iloc[0])
    assert run_truth["run_id"].tolist() == runs["run_id"].tolist()
    assert run_truth["eta_wear_end"].to_numpy() == pytest.approx([worn, worn], abs=1e-3)
    assert run_truth["wear_w_end"].to_numpy() == pytest.approx(1 - worn, abs=1e-3)
    assert run_truth["bit_life_m"].tolist() == [40.0, 40.0]
    change = events(result, "bit_change")
    assert change["hole_id"].tolist() == ["H003", "H006"]
    assert set(change["source"]) == {"operator"}


def test_torque_never_exceeds_a_lowered_limit() -> None:
    free = field_view(run_scenario(Scenario.model_validate(two_layer_raw())))
    raw = two_layer_raw(effects={"limits": {"enabled": True}})
    raw["rigs"][0]["limits"] = {"torque_max_nm": 9000}
    result = run_scenario(Scenario.model_validate(raw))
    limited = field_view(result)
    assert free["torque_nm"].max() > 9500
    assert limited["torque_nm"].max() <= 9000 * (1 + 1e-9)
    assert result.interval_truth["torque_bit_true_Nm"].max() <= 9000 * (1 + 1e-9)
    capped = (free["torque_nm"] > 9000).to_numpy()
    assert capped.any() and not capped.all()
    assert (limited.loc[capped, "feed_force_kn"] < 250).all()
    assert limited.loc[~capped, "feed_force_kn"].to_numpy() == pytest.approx(250.0)
    assert (limited.loc[capped, "pr_m_per_min"] < free.loc[capped, "pr_m_per_min"]).all()
    # The controller knows that it intervened: quality bit 32, state LIMIT and an event.
    log = result.interval
    assert ((log["quality"] & 32) > 0).to_numpy().tolist() == capped.tolist()
    assert (log.loc[capped, "state_main"] == "LIMIT").all()
    assert (log.loc[capped, "qfrac_control_intervention"] == 1.0).all()
    limit = events(result, "limit")
    assert len(limit) == 1
    assert limit["md_end_m"].iloc[0] - limit["md_start_m"].iloc[0] == pytest.approx(
        0.1 * capped.sum()
    )


def test_feed_speed_limit_caps_pr() -> None:
    raw = percussive_raw(geology={"units": {"rock": {"ucs_mean_mpa": 40}}})
    raw["rigs"][0]["hammer"] = "dth"  # no joint losses along the hole
    free = field_view(run_scenario(Scenario.model_validate(raw)))
    raw["effects"]["limits"] = {"enabled": True}
    capped = field_view(run_scenario(Scenario.model_validate(raw)))
    assert free["pr_m_per_min"].to_numpy() == pytest.approx(7.4, rel=0.01)
    assert capped["pr_m_per_min"].to_numpy() == pytest.approx(6.0)
    assert ((capped["quality"] & 32) > 0).all()


# ------------------------------------------------------ collar, rods, time, noise


def test_collar_ramps_controls_and_is_an_event() -> None:
    result = run(effects={"collar": {"enabled": True, "length_m": 0.5}})
    view, log = field_view(result), result.interval
    collar = (log["state_main"] == "COLLAR").to_numpy()
    assert collar.sum() == 5
    assert view.loc[collar, "depth_m"].max() < 0.5
    assert view["feed_force_kn"].iloc[0] == pytest.approx(250 * 0.55)
    assert view["rpm"].iloc[0] == pytest.approx(90 * 0.55)
    assert view.loc[~collar, "feed_force_kn"].to_numpy() == pytest.approx(250.0)
    assert np.all(np.diff(view.loc[collar, "pr_m_per_min"]) > 0)
    assert (log.loc[~collar, "state_main"] == "DRILL").all()
    event = events(result, "collar")
    assert event[["md_start_m", "md_end_m"]].to_numpy().ravel() == pytest.approx([0.0, 0.5])
    assert event["source"].tolist() == ["controller"]
    assert event["t_start_s"].iloc[0] == 0.0 and event["t_end_s"].iloc[0] > 0.0


def test_rod_change_stops_penetration_and_adds_time() -> None:
    raw = percussive_raw(effects={"rod_change": {"enabled": True, "time_s": 45.0}})
    raw["rigs"][0]["rod_length_m"] = 3.0
    with_rods = run_scenario(Scenario.model_validate(raw))
    raw["effects"]["rod_change"]["enabled"] = False
    without = run_scenario(Scenario.model_validate(raw))
    log, truth = with_rods.interval, with_rods.interval_truth
    affected = log[log["qfrac_non_drilling"] > 0]
    # 12 m hole, 3 m rods: changes at 3, 6 and 9 m; three 0.01 m steps span two intervals.
    assert affected["from_md_m"].to_numpy() == pytest.approx([3.0, 3.02, 6.0, 6.02, 9.0, 9.02])
    assert affected["qfrac_non_drilling"].to_numpy() == pytest.approx([1.0, 0.5] * 3)
    assert ((affected["quality"] & 4) > 0).all()
    assert affected["new_length_m"].to_numpy() == pytest.approx([0.0, 0.01] * 3)
    assert affected["rop_m_s"].iloc[0] == 0.0
    assert affected["state_main"].tolist() == ["ROD_CHANGE", "DRILL"] * 3
    assert np.isnan(truth.loc[affected.index[0], "se_true_MPa"])
    assert truth["se_true_MPa"].notna().sum() == len(log) - 3
    # Eq. L1: the half-drilled interval keeps the rate of its drilled part.
    assert affected["rop_m_s"].iloc[1] == pytest.approx(log["rop_m_s"].iloc[152], rel=1e-9)

    change = events(with_rods, "rod_change")
    assert change["md_start_m"].to_numpy() == pytest.approx([3.0, 6.0, 9.0])
    assert (change["t_end_s"] - change["t_start_s"]).to_numpy() == pytest.approx(45.0)
    assert log["rod_count"].iloc[[0, 149, 150, 599]].tolist() == [1, 1, 2, 4]
    drilling_time_lost = 3 * 3 * 0.01 / without.interval["rop_m_s"].iloc[0]
    t_end = with_rods.log["hole"]["t_end_s"].iloc[0]
    assert t_end - without.log["hole"]["t_end_s"].iloc[0] == pytest.approx(
        3 * 45.0 - drilling_time_lost, rel=0.02
    )
    # Each joint costs 4% of the delivered energy (eq. P2); the loss steps are truth events.
    pr = without.interval.set_index(without.interval["from_md_m"].round(2))["rop_m_s"]
    assert pr[4.0] / pr[1.0] == pytest.approx(0.96)
    assert pr[10.0] / pr[1.0] == pytest.approx(0.96**3)
    steps = truth_events(with_rods, "rod_joint_loss")
    assert steps["md_start_m"].to_numpy() == pytest.approx([3.0, 6.0, 9.0])
    assert steps["magnitude"].to_numpy() == pytest.approx([0.96, 0.96**2, 0.96**3])


def test_dth_and_single_pass_rotary_have_no_rod_changes() -> None:
    raw = percussive_raw(effects={"rod_change": {"enabled": True}})
    raw["rigs"][0].update({"hammer": "dth", "rod_length_m": 3.0})
    dth = run_scenario(Scenario.model_validate(raw))
    assert events(dth, "rod_change").empty
    assert truth_events(dth, "rod_joint_loss").empty
    assert (dth.interval["rod_count"] == 1).all()
    assert events(run(effects={"rod_change": {"enabled": True}}), "rod_change").empty
    multi_pass = run(
        effects={"rod_change": {"enabled": True}}, rigs=[{**ROTARY_RIG, "rod_length_m": 7.0}]
    )
    assert len(events(multi_pass, "rod_change")) == 2
    assert multi_pass.interval["rod_count"].max() == 3


def test_time_increases_monotonically_per_configuration(bench_raw: dict[str, Any]) -> None:
    result = run_scenario(Scenario.model_validate(bench_raw))
    holes = result.log["hole"]
    for _, rows in holes.groupby("config_id"):
        rows = rows.sort_values("order")
        assert rows["t_start_s"].iloc[0] == 0.0
        assert (rows["t_end_s"] > rows["t_start_s"]).all()
        assert np.all(np.diff(rows["t_start_s"]) > 0)
        assert (
            rows["t_start_s"].to_numpy()[1:] - rows["t_end_s"].to_numpy()[:-1]
        ) == pytest.approx(60.0)
    assert (holes["end_reason"] == "planned_depth").all()
    event = result.log["event"]
    assert (event["t_end_s"] >= event["t_start_s"]).all()


def test_time_follows_depth_over_pr_and_move_time() -> None:
    result = run(pattern={"cols": 2}, logging={"move_time_s": 100.0})
    rop = result.interval["rop_m_s"].iloc[0]
    holes = result.log["hole"]
    assert holes["t_start_s"].tolist() == pytest.approx([0.0, 15.0 / rop + 100.0])
    assert holes["t_end_s"].tolist() == pytest.approx([15.0 / rop, 30.0 / rop + 100.0])
    end = events(result, "end")
    assert end["t_start_s"].tolist() == pytest.approx(holes["t_end_s"].tolist())
    assert end["md_start_m"].tolist() == pytest.approx([15.0, 15.0])


def test_valid_time_is_blank_in_depth_mode_and_filled_in_time_mode() -> None:
    raw = Scenario.model_validate(uniform_raw()).to_dict()
    depth_mode = run_scenario(Scenario.model_validate(raw))
    assert depth_mode.log["rig_config"]["log_mode"].tolist() == ["depth"]
    assert depth_mode.interval["t_valid_s"].isna().all()
    raw["equipment"][0]["logger"]["log_mode"] = "time+depth"
    time_mode = run_scenario(Scenario.model_validate(raw))
    log = time_mode.interval
    assert log["t_valid_s"].to_numpy() == pytest.approx(0.1 / log["rop_m_s"].to_numpy())
    assert log["t_valid_s"].sum() == pytest.approx(time_mode.log["hole"]["t_end_s"].iloc[0])


def test_state_is_logged_only_if_the_controller_exports_it() -> None:
    raw = Scenario.model_validate(uniform_raw(effects={"collar": {"enabled": True}})).to_dict()
    raw["equipment"][0]["logger"]["exports_state"] = False
    result = run_scenario(Scenario.model_validate(raw))
    assert "state_main" not in result.interval.columns
    assert set(result.interval_truth["state_true"]) == {"COLLAR", "DRILL"}
    assert not result.log["rig_config"]["exports_state"].iloc[0]


def test_sensor_noise_keeps_truth_and_scatters_measurements() -> None:
    result = run(
        pattern={"cols": 4, "rows": 4},
        effects={"sensor_noise": {"enabled": True, "p_dropout": 0.0, "p_spike": 0.0}},
        rigs=[{**ROTARY_RIG, "sensor_gain": {"torque_nm": 1.1}}],
    )
    log, truth = result.interval, result.interval_truth
    log_ratio = np.log(log["rop_m_s"] / truth["rop_true_m_s"])
    assert log_ratio.std() == pytest.approx(0.05, rel=0.05)
    assert truth["rop_true_m_s"].nunique() == 1
    clean = run().interval
    assert np.median(log["p_rot_in"]) == pytest.approx(1.1 * clean["p_rot_in"].iloc[0], rel=0.01)
    assert np.median(log["p_feed_A"]) == pytest.approx(clean["p_feed_A"].iloc[0], rel=0.01)
    assert truth_events(result, "sensor_fault").empty
    assert (log["missing_frac"] == 0).all()


def test_dropouts_are_blank_and_spikes_stay_in_the_log() -> None:
    result = run(
        pattern={"cols": 4, "rows": 4},
        effects={"sensor_noise": {"enabled": True, "p_dropout": 0.01, "p_spike": 0.01}},
    )
    log = result.interval
    channels = ["rop_m_s", "p_feed_A", "rpm", "p_rot_in", "air_p", "p_feed_B", "p_rot_out"]
    assert [c for c in log.columns if c in channels] == [*channels[1:], "rop_m_s"]
    blank = log[channels].isna()
    assert blank.to_numpy().sum() > 100
    assert (log[channels].fillna(1.0) > 0).all().all()  # a dropout is not written as zero
    assert log["missing_frac"].to_numpy() == pytest.approx(blank.mean(axis=1).to_numpy())
    faults = truth_events(result, "sensor_fault")
    assert set(faults["cause"]) == {"dropout", "spike"}
    assert (faults["cause"] == "dropout").sum() == blank.to_numpy().sum()
    spikes = faults[faults["cause"] == "spike"]
    assert len(spikes) > 100
    # A spiked value is kept as it is; only the truth table says that it is a fault.
    reference = log[channels].median()
    keyed = log.set_index(["hole_id", "from_md_m"])
    for row in spikes.head(20).itertuples():
        value = keyed.loc[(row.hole_id, row.md_start_m), row.channel]
        assert value / reference[row.channel] > 5
    assert "sensor_fault" not in set(result.log["event"]["type"])
    # Values above the sensor range are marked as saturated from the log alone.
    saturated = (log["quality"] & 16) > 0
    assert saturated.any() and saturated.sum() <= len(spikes)
    # A blank feed pressure leaves the derived bit force blank too.
    assert log.loc[log["p_feed_A"].isna(), "wob_N"].isna().all()
    assert log.loc[log["rop_m_s"].isna(), "se_MPa"].isna().all()


# ------------------------------------------------------------- whole scenarios


def assert_tables_equal(a: RunResult, b: RunResult) -> None:
    for side in ("log", "truth"):
        for name, frame in getattr(a, side).items():
            pd.testing.assert_frame_equal(frame, getattr(b, side)[name])


def test_same_seed_same_result_and_different_seed_differs(bench_raw: dict[str, Any]) -> None:
    cfg = Scenario.model_validate(bench_raw)
    a, b = run_scenario(cfg), run_scenario(cfg)
    c = run_scenario(cfg.with_seed(cfg.seed + 1))
    assert_tables_equal(a, b)
    assert np.array_equal(a.grid.ucs_pa, b.grid.ucs_pa)
    assert not np.array_equal(a.grid.ucs_pa, c.grid.ucs_pa)
    assert not np.allclose(a.interval["rop_m_s"], c.interval["rop_m_s"], equal_nan=True)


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
    truth, other_truth = base.interval_truth, other_operation.interval_truth
    pd.testing.assert_series_equal(truth["ucs_MPa"], other_truth["ucs_MPa"])
    assert not truth["rop_true_m_s"].equals(other_truth["rop_true_m_s"])
    assert not base.interval["rop_m_s"].equals(other_operation.interval["rop_m_s"])
    # The sensor seed changes the measurements but not what the bit did.
    pd.testing.assert_frame_equal(truth, other_sensor.interval_truth)
    assert not base.interval["rop_m_s"].equals(other_sensor.interval["rop_m_s"])
    # The geology seed changes the rock.
    assert not np.array_equal(base.grid.ucs_pa, other_geology.grid.ucs_pa)


def test_geology_and_earlier_holes_do_not_depend_on_hole_count(bench_raw: dict[str, Any]) -> None:
    full = run_scenario(Scenario.model_validate(bench_raw))
    bench_raw["pattern"].update({"rows": 1, "assignment": "by_block"})
    fewer = run_scenario(Scenario.model_validate(bench_raw))
    assert np.array_equal(full.grid.ucs_pa, fewer.grid.ucs_pa)
    assert np.array_equal(full.grid.unit_id, fewer.grid.unit_id)
    for name in ("interval", "interval_truth"):
        a = {**full.log, **full.truth}[name]
        b = {**fewer.log, **fewer.truth}[name]
        first = a[a["hole_id"] == "H001"].reset_index(drop=True)
        first_fewer = b[b["hole_id"] == "H001"].reset_index(drop=True)
        pd.testing.assert_frame_equal(first, first_fewer)


def test_bench_scenario_output_shape_and_ranges(bench_raw: dict[str, Any]) -> None:
    result = run_scenario(Scenario.model_validate(bench_raw))
    log, truth, view = result.interval, result.interval_truth, field_view(result)
    assert len(result.holes) == len(result.log["hole"]) == 96
    assert len(log) == len(truth) == 96 * 150
    for name, frame in {**result.log, **result.truth}.items():
        assert tables.validate(name, frame) == []
    assert set(log["config_id"]) == {"R1", "R2"}
    assert set(result.log["event"]["type"]) <= {
        "collar",
        "limit",
        "rod_change",
        "end",
        "bit_change",
    }
    in_void = view["is_void"]
    assert in_void.sum() == 20
    assert set(view.loc[in_void, "hole_id"]) == {"H021"}
    assert view.loc[in_void, "pr_true_m_per_min"].to_numpy() == pytest.approx(5.0)
    faults = truth_events(result, "sensor_fault")
    faulty = pd.MultiIndex.from_frame(log[["hole_id", "from_md_m"]]).isin(
        pd.MultiIndex.from_frame(faults[["hole_id", "md_start_m"]])
    )
    clean = ~faulty & ~in_void & (log["state_main"] == "DRILL")
    assert view.loc[clean, "pr_m_per_min"].between(0.03, 1.0).all()
    assert view.loc[clean, "torque_nm"].between(2000, 15000 * 1.5).all()
    assert view["pr_true_m_per_min"].between(0.0, 5.0 + 1e-9).all()
    assert view["wear_factor"].between(0.65, 1.0).all()
    assert log["run_id"].nunique() >= 3
    by_unit = view.groupby("unit_name")["pr_true_m_per_min"].mean()
    assert by_unit["soft"] > by_unit["medium"] > by_unit["hard"]
    # A spiked return pressure can make the derived torque negative; the value is kept
    # and the specific energy of that interval stays blank.
    derived = ["torque_bit_Nm", "work_rot_J"]
    numeric = log.select_dtypes("number").drop(columns=["e_m", "n_m", "u_m", *derived])
    assert (numeric.fillna(0.0) >= 0).all().all()
    assert log.loc[log["work_rot_J"] < 0, "se_MPa"].isna().all()
    assert np.isfinite(truth.select_dtypes("number").drop(columns="m_cut_kg")).all().all()


def test_drift_scenario_output_shape_and_ranges(drift_raw: dict[str, Any]) -> None:
    result = run_scenario(Scenario.model_validate(drift_raw))
    log, view = result.interval, field_view(result)
    assert len(log) == len(result.interval_truth) == 42 * 200
    for name, frame in {**result.log, **result.truth}.items():
        assert tables.validate(name, frame) == []
    installed = [c for c in log.columns if c in ("p_perc", "p_feed_A", "p_rot_in", "p_damp")]
    assert installed == ["p_perc", "p_feed_A", "p_rot_in", "p_damp"]
    assert "rpm" not in log.columns and "air_p" not in log.columns
    assert view["pr_true_m_per_min"].max() <= 6.0 + 1e-9
    by_unit = view.groupby("unit_name")["pr_true_m_per_min"].mean()
    assert by_unit["soft"] > by_unit["medium"] > by_unit["hard"]
    # No calibration for the derived channels: they stay blank and bit 128 is set.
    assert log[["wob_N", "torque_bit_Nm", "se_MPa"]].isna().all().all()
    assert ((log["quality"] & 128) > 0).all()


def test_mixed_methods_leave_other_channels_blank() -> None:
    result = run(
        rigs=[copy.deepcopy(ROTARY_RIG), copy.deepcopy(PERCUSSIVE_RIG)],
        pattern={"cols": 2, "hole_length_m": 3.0, "assignment": "round_robin"},
        simulation={"dz_sim_m": 0.02},
        logging={"interval_m": None},
    )
    log = result.interval
    rotary, percussive = log[log["config_id"] == "R1"], log[log["config_id"] == "J1"]
    assert len(rotary) == 30 and len(percussive) == 150
    assert rotary["rpm"].notna().all() and rotary["p_perc"].isna().all()
    assert percussive["p_perc"].notna().all() and percussive["rpm"].isna().all()
    assert log["rop_m_s"].notna().all()
    # A channel that a configuration does not have is not a logging gap.
    assert ((log["quality"] & 256) == 0).all()
    assert (rotary["missing_frac"] == 0).all() and (percussive["missing_frac"] == 0).all()
    assert tables.validate("interval", log) == []


def test_hole_outside_grid_fails_before_simulation() -> None:
    with pytest.raises(ValueError, match="outside the rock grid"):
        run(pattern={"hole_length_m": 25.0})


def test_model_used_by_the_engine_is_not_mutated() -> None:
    cfg = Scenario.model_validate(uniform_raw())
    rig = cfg.rig_configs()[0]
    model = make_model(rig, cfg)
    rock = RockSamples(
        md_m=np.array([0.5]),
        unit_id=np.array([0]),
        ucs_pa=np.array([100e6]),
        abrasivity=np.array([0.5]),
        fracture_index=np.array([0.0]),
        is_void=np.array([False]),
    )
    load = BitLoad(wob_n=np.array([250e3]), rot_speed_rad_s=np.array([9.0]))
    tool = ToolState(bit_d_m=rig.bit_d_m)
    before = np.array(model.respond(rock, load, tool).rop_m_s)
    run_scenario(cfg)
    assert np.array_equal(model.respond(rock, load, tool).rop_m_s, before)
