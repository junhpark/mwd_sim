"""Virtual experiments of docs/SCENARIOS.md that need the time-domain engine
(docs/PHASE3.md). One scenario file and one test group per experiment. Results are
judged on the truth side."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mwd_sim.config import Scenario, load_scenario
from mwd_sim.contract.check import check_log
from mwd_sim.engine import RunResult, run_scenario

from .conftest import SCENARIO_DIR

EXPERIMENT_DIR = SCENARIO_DIR / "experiments"
TIME_EXPERIMENTS = (
    "T02_rod_joints_time",
    "T03_control",
    "T04_open_joint",
    "T06_air_supply",
    "T07_flush_only",
    "T08_sensor_faults",
    "T09_modes",
    "T10_thin_layer",
    "T11_reentry",
)
GOLDEN_T03 = Path(__file__).parent / "data" / "kit_v1" / "synthetic_T03.csv"
KEY = ["hole_id", "pass_id", "from_md_m", "to_md_m"]
ROCK_TRUTH = ["unit_id", "unit_name", "ucs_MPa", "abrasivity", "fracture_index", "void_frac"]
BIT_CONTROL = 32


@cache
def experiment(name: str) -> RunResult:
    return run_scenario(load_scenario(EXPERIMENT_DIR / f"{name}.yaml"))


def load_scenario_dict(raw: dict) -> Scenario:
    return Scenario.model_validate(raw)


def view(result: RunResult) -> pd.DataFrame:
    """Depth log and truth side by side."""
    return result.interval.merge(result.interval_truth, on=KEY, validate="one_to_one")


def by_hole(frame: pd.DataFrame, hole_id: str) -> pd.DataFrame:
    return frame[frame["hole_id"] == hole_id].reset_index(drop=True)


# -------------------------------------------------------------------------- common


@pytest.mark.parametrize("name", TIME_EXPERIMENTS)
def test_experiment_output_passes_the_checker(name: str) -> None:
    result = experiment(name)
    assert result.scenario.name == name
    assert result.scenario.engine.kind == "time_domain"
    report = check_log(result.log)
    assert [f for f in report.findings if f.severity == "error"] == []


def test_experiment_is_reproducible() -> None:
    name = "T09_modes"
    first = experiment(name)
    again = run_scenario(load_scenario(EXPERIMENT_DIR / f"{name}.yaml"))
    for table, frame in first.log.items():
        assert frame.equals(again.log[table]), table
    for table, frame in first.truth.items():
        assert frame.equals(again.truth[table]), table


# ----------------------------------------------------------------------------- T02


def test_t02_connections_are_pauses_outside_the_valid_time() -> None:
    result = experiment("T02_rod_joints_time")
    pause_s = result.scenario.effects.rod_change.time_s
    events = result.log["event"]
    for hole_id in ("TH1", "DTH1"):
        changes = events[(events["hole_id"] == hole_id) & (events["type"] == "rod_change")]
        assert changes["md_start_m"].to_numpy() == pytest.approx([1.5, 3.0, 4.5], abs=1e-3)
        assert (changes["t_end_s"] - changes["t_start_s"]).to_numpy() == pytest.approx(pause_s)
        assert (changes["md_end_m"] == changes["md_start_m"]).all()  # the bottom stays
        log = by_hole(result.interval, hole_id)
        idle = log["t_total_s"] - log["t_valid_s"]
        joints = log["from_md_m"].isin([1.5, 3.0, 4.5])
        # The pause is in the total time of the interval that holds the connection and
        # nowhere in the valid time. The start of the ramp, in which the bit does not
        # advance yet, is lost time as well.
        ramp_s = result.rig_configs[0].tuning["ramp_s"]
        assert (idle[joints] >= pause_s - 0.1).all()
        assert (idle[joints] <= pause_s + ramp_s + 0.1).all()
        assert idle[~joints].to_numpy() == pytest.approx(0.0, abs=1e-9)
        steady = log[~joints & (log["from_md_m"] >= 0.5)]
        rate = steady["new_length_m"] / steady["t_valid_s"]
        at_joint = log[joints]
        joint_rate = at_joint["new_length_m"] / at_joint["t_valid_s"]
        # The rate of an interval with a connection is not pulled down by the pause.
        assert joint_rate.min() > 0.7 * rate.min()
        assert log["rod_count"].tolist() == [1 + int(md // 1.5) for md in log["from_md_m"]]
        sample = result.log["sample"]
        paused = sample[(sample["hole_id"] == hole_id) & (sample["state"] == "ROD_CHANGE")]
        assert len(paused) == pytest.approx(3 * pause_s * 10, abs=3)
        # Only the sample in which a pause starts still holds an advance.
        assert (paused["rop_m_s"] > 0).sum() <= 3 and paused["bottom_m"].nunique() == 3
        assert (paused["feed_cmd"] == 0).all() and (paused["rpm_cmd"] == 0).all()


def test_t02_top_hammer_loses_energy_at_every_joint() -> None:
    result = experiment("T02_rod_joints_time")
    truth = by_hole(result.interval_truth, "TH1")
    efficiency = result.rig_configs[0].actual.string.joint_efficiency
    plateaus = [
        truth[(truth["from_md_m"] >= 1.5 * k + 0.05) & (truth["to_md_m"] <= 1.5 * (k + 1))]
        for k in range(4)
    ]
    energies = [float(plateau["e_abs_J"].iloc[2:].mean()) for plateau in plateaus]
    for k, plateau in enumerate(plateaus):
        assert plateau["eta_transfer"].to_numpy() == pytest.approx(efficiency**k)
        assert plateau["e_abs_J"].iloc[2:].to_numpy() == pytest.approx(energies[k], rel=1e-6)
    assert np.array(energies[1:]) / np.array(energies[:-1]) == pytest.approx(efficiency, rel=1e-6)
    rates = [float(plateau["rop_true_m_s"].iloc[2:].mean()) for plateau in plateaus]
    assert all(later < earlier for earlier, later in zip(rates, rates[1:], strict=False))


def test_t02_dth_has_no_steps() -> None:
    result = experiment("T02_rod_joints_time")
    truth = by_hole(result.interval_truth, "DTH1")
    steady = truth[(truth["from_md_m"] >= 0.5) & ~truth["from_md_m"].isin([1.5, 3.0, 4.5])]
    assert (steady["eta_transfer"] == 1.0).all()
    assert steady["e_abs_J"].to_numpy() == pytest.approx(steady["e_abs_J"].iloc[0], rel=1e-6)
    assert steady["rop_true_m_s"].to_numpy() == pytest.approx(
        steady["rop_true_m_s"].iloc[0], rel=2e-3
    )
    # The longer string hangs on the bit: the force grows with every rod.
    force = [
        float(steady.loc[steady["from_md_m"] // 1.5 == k, "wob_true_N"].iloc[3:].mean())
        for k in range(4)
    ]
    assert all(later > earlier for earlier, later in zip(force, force[1:], strict=False))


def test_t02_joints_are_not_geology() -> None:
    result = experiment("T02_rod_joints_time")
    events = result.truth["event_truth"]
    assert set(events["type"]) == {"rod_joint_loss"}
    assert set(events["hole_id"]) == {"TH1"}
    assert not {"unit_boundary", "void", "contact_loss"} & set(events["type"])


# ----------------------------------------------------------------------------- T03

TARGET_M_S = 1.754241 / 60.0


def test_t03_constant_feed_follows_the_reference_file() -> None:
    result = experiment("T03_control")
    golden = pd.read_csv(GOLDEN_T03, encoding="utf-8-sig")
    truth = by_hole(result.interval_truth, "FEED")
    assert truth["from_md_m"].to_numpy() == pytest.approx(golden["from_m"].to_numpy())
    # Not compared: the first 0.5 m and one interval on each side of a change.
    keep = truth["from_md_m"] >= 0.5
    for boundary in (8.0, 10.0, 11.0):
        keep &= (truth["to_md_m"] < boundary - 1e-9) | (truth["from_md_m"] > boundary + 1e-9)
    rate_m_min = truth["rop_true_m_s"] * 60.0
    ratio = rate_m_min[keep] / golden["rop_m_min"][keep]
    assert len(ratio) == len(truth) - 10 - 6
    assert ratio.to_numpy() == pytest.approx(1.0, abs=0.01)
    log = by_hole(result.interval, "FEED")
    assert log["p_perc"].to_numpy() == pytest.approx(200.0e5, rel=1e-3)
    assert (log["state_main"] == "DRILL").all() and (log["quality"] == 0).all()


def test_t03_constant_rate_raises_the_percussion_pressure() -> None:
    result = experiment("T03_control")
    both = by_hole(view(result), "ROP")
    assert result.rig_configs[1].entry.control.mode == "const_rop"
    hard = both[(both["from_md_m"] >= 8.0) & (both["to_md_m"] <= 10.0)]
    # Rate over the hard zone, and interval by interval once the loop has settled.
    mean = hard["rock_length_m"].sum() / hard["t_valid_s"].sum()
    assert mean == pytest.approx(TARGET_M_S, rel=0.03)
    settled = hard[hard["from_md_m"] >= 8.25]
    assert settled["rop_true_m_s"].to_numpy() == pytest.approx(TARGET_M_S, rel=0.01)
    assert settled["rop_m_s"].to_numpy() == pytest.approx(TARGET_M_S, rel=0.01)
    before = both[(both["from_md_m"] >= 6.0) & (both["to_md_m"] <= 8.0)]
    assert before["p_perc"].to_numpy() == pytest.approx(200.0e5, rel=1e-3)
    assert settled["p_perc"].min() > 1.5 * before["p_perc"].max()
    assert settled["p_perc"].max() < 350.0e5
    # The same pressure answers the halved tool efficiency: the log cannot tell them.
    worn = both[both["from_md_m"] >= 11.25]
    assert worn["p_perc"].mean() == pytest.approx(settled["p_perc"].mean(), rel=1e-3)
    assert worn["s_break_MPa"].iloc[0] == 200.0 and settled["s_break_MPa"].iloc[0] == 400.0
    assert (both["state_main"] == "DRILL").all()
    assert (both["quality"].astype(int) & BIT_CONTROL == 0).all()
    assert not (result.log["event"]["hole_id"] == "ROP").any() or set(
        result.log["event"].query("hole_id == 'ROP'")["type"]
    ) == {"end"}


def test_t03_without_margin_the_rate_error_stays() -> None:
    result = experiment("T03_control")
    both = by_hole(view(result), "SHORT")
    hard = both[(both["from_md_m"] >= 8.25) & (both["to_md_m"] <= 10.0)]
    assert hard["p_perc"].to_numpy() == pytest.approx(240.0e5, rel=1e-6)  # at its limit
    assert (hard["rop_true_m_s"] < 0.7 * TARGET_M_S).all()
    assert (hard["state_main"] == "LIMIT").all()
    assert (hard["quality"].astype(int) & BIT_CONTROL == BIT_CONTROL).all()
    assert (hard["qfrac_control_intervention"] == 1.0).all()
    events = result.log["event"].query("hole_id == 'SHORT' and type == 'limit'")
    assert events["result"].tolist() == ["control_output", "control_output"]
    assert events["md_start_m"].to_numpy() == pytest.approx([8.0, 11.0], abs=0.05)
    assert events["md_end_m"].to_numpy() == pytest.approx([10.0, 12.0], abs=0.1)
    # Outside the hard zone the loop holds its target without intervention.
    free = both[(both["from_md_m"] >= 1.0) & (both["to_md_m"] <= 7.9)]
    assert free["rop_true_m_s"].to_numpy() == pytest.approx(TARGET_M_S, rel=0.01)
    assert (free["quality"] == 0).all()


def test_t03_rock_truth_does_not_depend_on_the_mode() -> None:
    truth = experiment("T03_control").interval_truth
    reference = by_hole(truth, "FEED")
    for hole_id in ("ROP", "SHORT"):
        other = by_hole(truth, hole_id)
        assert other[[*ROCK_TRUTH, "s_break_MPa"]].equals(reference[[*ROCK_TRUTH, "s_break_MPa"]])


# ----------------------------------------------------------------------------- T09


def test_t09_modes_see_the_same_rock() -> None:
    truth = experiment("T09_modes").interval_truth
    for a, b in (("A1", "B1"), ("A2", "B2")):
        feed, rate = by_hole(truth, a), by_hole(truth, b)
        assert feed[["from_md_m", "to_md_m", *ROCK_TRUTH]].equals(
            rate[["from_md_m", "to_md_m", *ROCK_TRUTH]]
        )
        assert feed[["s_break_MPa", "e_threshold_J"]].equals(rate[["s_break_MPa", "e_threshold_J"]])


def test_t09_measured_values_differ_by_mode() -> None:
    result = experiment("T09_modes")
    both = view(result)
    target = 1.5 / 60.0
    for a, b in (("A1", "B1"), ("A2", "B2")):
        feed, rate = by_hole(both, a), by_hole(both, b)
        feed, rate = feed[feed["from_md_m"] >= 0.5], rate[rate["from_md_m"] >= 0.5]
        # Constant feed: the pressure is fixed and the rate follows the rock.
        assert feed["p_perc"].to_numpy() == pytest.approx(160.0e5, rel=1e-3)
        assert feed["rop_m_s"].max() > 2.0 * feed["rop_m_s"].min()
        # Constant rate: the rate is fixed (but for the step at the unit boundary) and
        # the percussion pressure follows the rock.
        assert np.median(np.abs(rate["rop_m_s"] / target - 1.0)) < 0.005
        assert (np.abs(rate["rop_m_s"] / target - 1.0) < 0.02).mean() > 0.9
        assert rate["p_perc"].max() > 1.4 * rate["p_perc"].min()
        hard = rate["unit_name"] == "hard"
        assert rate.loc[hard, "p_perc"].min() > rate.loc[~hard, "p_perc"].iloc[3:].max()
        # Harder rock: slower under constant feed, more pressure under constant rate.
        assert np.corrcoef(feed["ucs_MPa"], feed["rop_m_s"])[0, 1] < -0.9
        assert np.corrcoef(rate["ucs_MPa"], rate["p_perc"])[0, 1] > 0.9


# ----------------------------------------------------------------------------- T06

T06_FROM_M = 1.0


def t06(hole_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Intervals of a hole before and after the injected cause sets in."""
    frame = by_hole(view(experiment("T06_air_supply")), hole_id)
    before = frame[frame["from_md_m"].between(0.5, T06_FROM_M - 0.1)]
    after = frame[frame["from_md_m"] >= T06_FROM_M + 0.1]
    return before, after


@pytest.mark.parametrize("hole_id", ["S1", "W1", "S2", "W2"])
def test_t06_both_causes_weaken_the_hammer(hole_id: str) -> None:
    before, after = t06(hole_id)
    assert before["dp_hammer_Pa"].to_numpy() == pytest.approx(24.0e5, rel=1e-6)
    assert after["dp_hammer_Pa"].max() < 0.98 * 24.0e5
    assert after["rop_true_m_s"].max() < 0.97 * before["rop_true_m_s"].min()
    assert after["rop_m_s"].mean() < 0.97 * before["rop_m_s"].mean()


def test_t06_the_truth_side_names_the_cause() -> None:
    events = experiment("T06_air_supply").truth["event_truth"]
    events = events[events["type"].isin(["supply_drop", "backpressure_rise"])]
    kinds = {hole_id: set(group["type"]) for hole_id, group in events.groupby("hole_id")}
    assert kinds == {
        "S1": {"supply_drop"},
        "S2": {"supply_drop"},
        "W1": {"backpressure_rise"},
        "W2": {"backpressure_rise"},
    }
    assert events["md_start_m"].to_numpy() == pytest.approx(T06_FROM_M)
    assert events["md_end_m"].to_numpy() == pytest.approx(2.0)
    drop = events[events["type"] == "supply_drop"]
    assert set(drop["cause"]) == {"injected"}
    assert drop["magnitude"].to_numpy() == pytest.approx(0.9)


def test_t06_only_the_supply_drop_shows_in_the_supply_pressure() -> None:
    before, after = t06("S1")
    assert after["air_p"].max() < before["air_p"].min() - 0.5e5
    assert after["air_q_ref"].max() < 0.98 * before["air_q_ref"].min()
    before, after = t06("W1")
    assert after["air_p"].to_numpy() == pytest.approx(before["air_p"].iloc[0])
    assert after["air_q_ref"].to_numpy() == pytest.approx(before["air_q_ref"].iloc[0])
    # The return velocity tells them apart on the truth side as well.
    assert t06("W1")[1]["u_return_m_s"].max() < t06("S1")[1]["u_return_m_s"].min()


def test_t06_without_the_air_channels_the_two_holes_look_the_same() -> None:
    result = experiment("T06_air_supply")
    blind = result.interval[result.interval["hole_id"].isin(["S2", "W2"])].dropna(axis=1, how="all")
    assert not {"air_p", "air_q_ref"} & set(blind.columns)
    supply, water = by_hole(blind, "S2"), by_hole(blind, "W2")
    channels = ["rop_m_s", "p_feed_A", "p_feed_B", "p_rot_in", "p_rot_out", "rpm"]
    settled = (supply["from_md_m"] < T06_FROM_M) | (supply["from_md_m"] >= T06_FROM_M + 0.1)
    for name in channels:
        assert supply.loc[settled, name].to_numpy() == pytest.approx(
            water.loc[settled, name].to_numpy(), rel=2e-3
        ), name
    # With the air channels the same two causes differ.
    seen = result.interval[result.interval["hole_id"].isin(["S1", "W1"])]
    after = seen[seen["from_md_m"] >= T06_FROM_M + 0.1]
    air = after.groupby("hole_id")["air_p"].mean()
    assert air["W1"] - air["S1"] > 0.5e5


# ----------------------------------------------------------------------------- T07

T07_FLUSH_S = 20.0


def test_t07_low_clearing_capacity_fills_the_hole_with_cuttings() -> None:
    both = view(experiment("T07_flush_only"))
    free = both[both["from_md_m"].between(0.5, 0.9)]
    choked = both[both["from_md_m"].between(1.6, 1.9)]
    assert choked["m_cut_kg"].min() > 5.0 * free["m_cut_kg"].max()
    assert choked["eta_clear"].max() < 0.7 * free["eta_clear"].min()
    assert choked["rop_true_m_s"].max() < 0.7 * free["rop_true_m_s"].min()
    assert choked["rop_m_s"].max() < 0.7 * free["rop_m_s"].min()
    # The cuttings pile up along the zone.
    zone = both[both["from_md_m"].between(1.0, 1.9)]
    assert (np.diff(zone["m_cut_kg"]) > 0).all()
    events = experiment("T07_flush_only").truth["event_truth"]
    loss = events[events["type"] == "clearing_loss"].iloc[0]
    assert (loss["md_start_m"], loss["md_end_m"]) == pytest.approx((1.0, 3.0))
    assert loss["magnitude"] == pytest.approx(0.1)


def test_t07_flushing_clears_the_hole_without_drilling_or_wear() -> None:
    result = experiment("T07_flush_only")
    key = ["hole_id", "pass_id", "t_s", "seq"]
    table = result.log["sample"].merge(result.truth["sample_truth"], on=key)
    flush = table[table["state"] == "FLUSH_ONLY"]
    assert len(flush) == pytest.approx(T07_FLUSH_S * 10, abs=1)
    settled = flush.iloc[5:]
    assert (np.diff(settled["m_cut_kg"]) < 0).all()
    assert settled["m_cut_kg"].iloc[-1] < 0.01 * flush["m_cut_kg"].iloc[0]
    assert (settled["rop_m_s"] == 0.0).all()
    assert settled["bottom_m"].nunique() == 1
    assert settled["h_bottom_m"].nunique() == 1
    assert settled["wear_w"].nunique() == 1
    assert (settled["water_q"] > 0).all()
    assert (settled["rpm"] > 100).all()
    # Wear never goes down, with or without flushing.
    assert (np.diff(table["wear_w"]) >= 0).all()
    assert table["wear_w"].iloc[-1] > settled["wear_w"].iloc[0]
    event = result.log["event"]
    event = event[event["type"] == "flush_only"].iloc[0]
    assert event["t_end_s"] - event["t_start_s"] == pytest.approx(T07_FLUSH_S)
    assert event["md_start_m"] == pytest.approx(2.0, abs=2e-3)
    assert event["source"] == "operator"


def test_t07_the_flushing_time_is_not_valid_time() -> None:
    result = experiment("T07_flush_only")
    both = view(result)
    row = both[np.isclose(both["from_md_m"], 2.0)].iloc[0]
    others = both[~np.isclose(both["from_md_m"], 2.0) & (both["from_md_m"] > 0.1)]
    idle = row["t_total_s"] - row["t_valid_s"]
    ramp_s = result.rig_configs[0].tuning["ramp_s"]
    # The flushing time, and the moment in which the feed comes back before the
    # bottom moves again.
    assert T07_FLUSH_S - 0.1 <= idle <= T07_FLUSH_S + ramp_s + 0.1
    assert (others["t_total_s"] - others["t_valid_s"]).to_numpy() == pytest.approx(0.0, abs=1e-9)
    assert row["work_lost_J"] > 0.0
    assert (others["work_lost_J"] == 0.0).all()
    assert row["new_length_m"] == pytest.approx(0.05)
    assert row["state_true"] == "FLUSH_ONLY"
    # After the flushing the hole drills faster than before it, until it fills again.
    before = both[np.isclose(both["from_md_m"], 1.95)].iloc[0]
    after = both[np.isclose(both["from_md_m"], 2.05)].iloc[0]
    assert after["rop_true_m_s"] > 1.3 * before["rop_true_m_s"]
    assert after["eta_clear"] > before["eta_clear"]


def test_t07_mass_balance() -> None:
    result = run_scenario(load_scenario(EXPERIMENT_DIR / "T07_flush_only.yaml"), keep_steps=True)
    totals = result.steps["F1"]
    residual = totals.cuttings_in_kg - totals.cuttings_out_kg - totals.cuttings_left_kg
    assert abs(residual) <= 1e-9 * totals.cuttings_in_kg
    rig = result.rig_configs[0]
    assert totals.cuttings_in_kg == pytest.approx(
        2700.0 * rig.bit_area_m2 * totals.rock_length_m, rel=1e-9
    )
    assert (result.truth["sample_truth"]["m_cut_kg"] >= 0.0).all()


# ----------------------------------------------------------------------------- T04

T04_APPARENT_M = 0.10 / np.cos(np.radians(60.0))  # b / |N·t| (eq. G4)


def test_t04_the_opening_has_its_apparent_length() -> None:
    result = experiment("T04_open_joint")
    events = result.truth["event_truth"]
    assert set(events["hole_id"]) == {"A"}  # the hole outside the radius has no event
    assert list(events["type"]) == ["contact_loss", "joint_cross", "contact_regain"]
    loss = events[events["type"] == "contact_loss"].iloc[0]
    regain = events[events["type"] == "contact_regain"].iloc[0]
    assert loss["cause"] == "joint"
    assert loss["md_end_m"] - loss["md_start_m"] == pytest.approx(T04_APPARENT_M, rel=1e-9)
    assert (loss["md_start_m"], loss["md_end_m"]) == pytest.approx((1.4, 1.6), abs=1e-9)
    assert regain["md_start_m"] - loss["md_start_m"] == pytest.approx(T04_APPARENT_M, abs=2e-3)
    cross = events[events["type"] == "joint_cross"].iloc[0]
    assert (cross["md_start_m"], cross["md_end_m"]) == pytest.approx((1.4, 1.6), abs=1e-9)
    joints = result.truth["joints"]
    assert len(joints) == 1
    assert (joints["radius_m"].iloc[0], joints["thickness_m"].iloc[0]) == (1.0, 0.10)


def test_t04_no_force_in_the_opening_and_a_peak_after_it() -> None:
    result = experiment("T04_open_joint")
    key = ["hole_id", "pass_id", "t_s", "seq"]
    table = result.log["sample"].merge(result.truth["sample_truth"], on=key)
    hole = table[table["hole_id"] == "A"]
    steady = hole[hole["h_bottom_m"].between(0.8, 1.3)]
    flight = hole[(hole["h_bottom_m"] == 1.6) & (hole["x_bit_m"] < 1.59)]
    assert len(flight) > 10
    assert (flight["wob_true_N"] == 0.0).all()
    assert (flight["torque_bit_true_Nm"] == 0.0).all()
    # The rotation only turns against the idle and wall torque: less load.
    load = flight["p_rot_in"] - flight["p_rot_out"]
    assert load.iloc[3:].max() < 0.2 * (steady["p_rot_in"] - steady["p_rot_out"]).mean()
    assert flight["p_feed_A"].iloc[3:].max() < 0.2 * steady["p_feed_A"].mean()
    # The free advance runs at the speed limit of the feed, and the bit lands harder
    # than it drills.
    rig = result.rig_configs[0]
    assert flight["rop_m_s"].iloc[3:].to_numpy() == pytest.approx(
        rig.limits.feed_speed_max_m_s, rel=1e-3
    )
    after = hole[hole["h_bottom_m"] > 1.6]
    assert after["wob_true_N"].max() > 1.02 * steady["wob_true_N"].mean()
    assert after["wob_true_N"].iloc[20:].mean() == pytest.approx(
        steady["wob_true_N"].mean(), rel=0.01
    )
    # The other hole never loses contact.
    other = table[(table["hole_id"] == "B") & (table["state"] == "DRILL")]
    assert (other["wob_true_N"].iloc[20:] > 0.9 * steady["wob_true_N"].mean()).all()


def test_t04_the_opening_is_not_rock() -> None:
    both = view(experiment("T04_open_joint"))
    crossed, missed = by_hole(both, "A"), by_hole(both, "B")
    assert missed["rock_length_m"].sum() - crossed["rock_length_m"].sum() == pytest.approx(
        T04_APPARENT_M, abs=1e-3
    )
    assert crossed["rock_length_m"].sum() == pytest.approx(3.0 - T04_APPARENT_M, abs=2e-3)
    # The logger cannot tell the free advance from drilling: its new length is whole.
    assert crossed["new_length_m"].sum() == pytest.approx(3.0)
    inside = crossed[crossed["from_md_m"].between(1.4, 1.55)]
    assert inside["void_frac"].to_numpy() == pytest.approx(1.0)
    assert inside["rock_length_m"].iloc[1:-1].to_numpy() == pytest.approx(0.0, abs=1e-12)
    assert (missed["void_frac"] == 0.0).all()


# ----------------------------------------------------------------------------- T10

T10_HOLES = ("L02", "L05", "L10")
T10_LAYER_M = (1.03 - 0.015 / np.cos(np.radians(30.0)), 1.03 + 0.015 / np.cos(np.radians(30.0)))


def t10_dip(result: RunResult, hole_id: str) -> float:
    """Lowest rate near the layer as a share of the rate away from it."""
    frame = by_hole(result.interval, hole_id)
    base = frame[(frame["from_md_m"] >= 0.5) & (frame["to_md_m"] <= 0.9)]["rop_m_s"].mean()
    near = frame[(frame["from_md_m"] >= 0.9) & (frame["to_md_m"] <= 1.2)]["rop_m_s"].min()
    return float(near / base)


def test_t10_a_coarser_log_shows_a_smaller_drop() -> None:
    result = experiment("T10_thin_layer")
    assert [
        round(float(by_hole(result.interval, h)["to_md_m"].diff().median()), 3) for h in T10_HOLES
    ] == [0.02, 0.05, 0.10]
    dips = [t10_dip(result, hole_id) for hole_id in T10_HOLES]
    assert dips[0] < dips[1] < dips[2] < 0.7
    assert dips[2] - dips[0] > 0.15
    # The holes drill the same rock in the same time: only the record differs.
    times = result.log["hole"].set_index("hole_id")
    lengths = (times["t_end_s"] - times["t_start_s"]).to_numpy()
    assert lengths == pytest.approx(lengths[0], rel=1e-9)


def test_t10_the_truth_side_has_the_layer() -> None:
    result = experiment("T10_thin_layer")
    events = result.truth["event_truth"]
    assert list(events["type"]) == ["joint_cross"] * 3
    assert events["md_start_m"].to_numpy() == pytest.approx(T10_LAYER_M[0], abs=1e-9)
    assert events["md_end_m"].to_numpy() == pytest.approx(T10_LAYER_M[1], abs=1e-9)
    assert events["magnitude"].to_numpy() == pytest.approx(0.03)
    joints = result.truth["joints"]
    assert (joints["kind"].iloc[0], joints["unit_name"].iloc[0]) == ("thin_layer", "hard")
    assert joints["thickness_m"].iloc[0] == 0.03
    # The 2 cm interval inside the layer is all hard rock; coarser ones are a blend.
    truth = result.interval_truth
    fine = by_hole(truth, "L02")
    inside = fine[np.isclose(fine["from_md_m"], 1.02)].iloc[0]
    assert (inside["unit_name"], inside["ucs_MPa"]) == ("hard", pytest.approx(240.0))
    coarse = by_hole(truth, "L10")
    blend = coarse[np.isclose(coarse["from_md_m"], 1.0)].iloc[0]
    share = (T10_LAYER_M[1] - T10_LAYER_M[0]) / 0.10
    assert blend["ucs_MPa"] == pytest.approx(80.0 + share * 160.0)
    assert blend["unit_name"] == "rock"


def test_t10_the_layer_does_not_move_with_the_grid() -> None:
    cfg = load_scenario(EXPERIMENT_DIR / "T10_thin_layer.yaml")
    raw = cfg.model_dump(mode="json", by_alias=True)
    raw["geology"]["grid"]["cell_m"] = [0.5, 0.5, 0.25]
    raw["engine"]["dz_m"] = 0.005
    raw["pattern"]["holes"] = raw["pattern"]["holes"][:1]
    raw["equipment"] = raw["equipment"][:1]
    fine = run_scenario(load_scenario_dict(raw))
    base = experiment("T10_thin_layer")
    columns = ["md_start_m", "md_end_m", "type", "cause", "magnitude"]
    a = base.truth["event_truth"].query("hole_id == 'L02'")[columns].reset_index(drop=True)
    b = fine.truth["event_truth"][columns].reset_index(drop=True)
    assert a.equals(b)
    assert t10_dip(fine, "L02") == pytest.approx(t10_dip(base, "L02"), rel=0.01)


# ----------------------------------------------------------------------------- T08

BIT_DEPTH_ERROR, BIT_NON_DRILLING, BIT_REENTRY, BIT_SATURATED = 2, 4, 8, 16


def test_t08_a_frozen_channel_is_found_by_the_logger() -> None:
    result = experiment("T08_sensor_faults")
    events = result.log["event"]
    frozen = events[events["type"] == "value_frozen"]
    assert list(frozen["result"]) == ["rpm"]  # the saturated channel is not frozen
    event = frozen.iloc[0]
    assert event["source"] == "logger"
    assert event["md_start_m"] == pytest.approx(0.5, abs=5e-3)
    assert event["t_end_s"] - event["t_start_s"] == pytest.approx(5.0, abs=0.25)
    sample = result.log["sample"]
    during = sample[sample["t_s"].between(event["t_start_s"], event["t_end_s"] - 0.05)]
    assert during["rpm"].nunique() == 1
    # Everywhere else the noise moves it: no other long run of one value.
    other = sample[~sample["t_s"].between(event["t_start_s"], event["t_end_s"])]["rpm"]
    runs = other.groupby((other != other.shift()).cumsum()).size()
    assert runs.max() <= 4
    # The cause is on the truth side only.
    truth = result.truth["event_truth"]
    fault = truth[(truth["type"] == "sensor_fault") & (truth["cause"] == "frozen")].iloc[0]
    assert fault["channel"] == "rpm"
    assert fault["md_start_m"] == pytest.approx(0.5, abs=1e-3)
    # The true head speed kept moving while the channel stood still.
    key = ["hole_id", "pass_id", "t_s", "seq"]
    true = during.merge(result.truth["sample_truth"], on=key)["rot_speed_true_rad_s"]
    assert true.nunique() > 1


def test_t08_a_saturated_pressure_blanks_the_derived_values() -> None:
    result = experiment("T08_sensor_faults")
    both = view(result)
    top = result.rig_configs[0].sensors["p_rot_in"].range[1]
    assert top == 6.9e6
    cut = both[(both["quality"] & BIT_SATURATED) > 0]
    assert cut["from_md_m"].min() >= 1.2
    assert cut["to_md_m"].max() <= 1.8 + 1e-9
    assert len(cut) >= 6
    assert (cut["qfrac_saturated"] > 0).all()
    full = cut[cut["qfrac_saturated"] == 1.0]
    assert len(full) >= 4
    assert (full["p_rot_in"] == top).all()
    assert full["torque_bit_Nm"].isna().all()
    assert cut["se_MPa"].isna().all()
    # The true torque is above what the cut pressure would give.
    free = both[both["from_md_m"].between(0.6, 1.0)]
    assert full["torque_bit_true_Nm"].min() > free["torque_bit_true_Nm"].max()
    # Specific energy is finite or blank everywhere, never infinite.
    se = both["se_MPa"].to_numpy()
    assert np.all(np.isfinite(se) | np.isnan(se))
    assert np.isfinite(both[(both["quality"] & BIT_SATURATED) == 0]["se_MPa"]).all()


def test_t08_a_depth_jump_does_not_move_the_trusted_bottom() -> None:
    result = experiment("T08_sensor_faults")
    key = ["hole_id", "pass_id", "t_s", "seq"]
    table = result.log["sample"].merge(result.truth["sample_truth"], on=key)
    events = result.log["event"]
    jump = events[events["type"] == "depth_jump"].iloc[0]
    assert jump["source"] == "logger"
    assert jump["md_start_m"] == pytest.approx(2.4, abs=5e-3)
    assert jump["t_end_s"] - jump["t_start_s"] == pytest.approx(5.0, abs=0.15)
    flagged = table[(table["quality"] & BIT_DEPTH_ERROR) > 0]
    assert len(flagged) == pytest.approx(50, abs=1)
    # The sensor reads half a metre more; the trusted bottom follows the bit.
    assert (flagged["md_m"] - flagged["x_bit_m"]).to_numpy() == pytest.approx(0.5, abs=1e-3)
    drilling = table[table["state"] == "DRILL"]
    assert (drilling["bottom_m"] - drilling["x_bit_m"]).abs().max() < 2e-3
    steps = table["bottom_m"].diff().dropna()
    assert steps.min() >= 0.0
    assert steps.max() < 0.01
    assert table["bottom_m"].max() == pytest.approx(3.0, abs=1e-3)
    assert table["md_m"].max() > 2.9  # the jump is in the time log as it was read
    # Quality bit 2 on the depth intervals of the jump, and nowhere else.
    interval = result.interval
    marked = interval[(interval["quality"] & BIT_DEPTH_ERROR) > 0]
    assert marked["from_md_m"].min() == pytest.approx(2.4)
    assert marked["to_md_m"].max() <= 2.55 + 1e-9
    assert interval["new_length_m"].sum() == pytest.approx(3.0, abs=1e-3)
    truth = result.truth["event_truth"]
    fault = truth[(truth["type"] == "sensor_fault") & (truth["cause"] == "depth_jump")].iloc[0]
    assert (fault["channel"], fault["magnitude"]) == ("md_m", 0.5)


def test_t08_the_checker_finds_the_jump_as_a_warning(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from mwd_sim.cli import app

    runner = CliRunner()
    scenario = str(EXPERIMENT_DIR / "T08_sensor_faults.yaml")
    out = tmp_path / "t08"
    made = runner.invoke(app, ["run", scenario, "--out", str(out), "--no-plots"])
    assert made.exit_code == 0, made.output
    checked = runner.invoke(app, ["check", str(out)])
    assert checked.exit_code == 0, checked.output
    assert "depth_jump warning" in " ".join(checked.output.split())
    assert "0 error(s)" in checked.output
    assert "quality column: 0 rows differ" in checked.output


# ----------------------------------------------------------------------------- T11


def test_t11_the_second_pass_only_adds_the_last_decimetre() -> None:
    result = experiment("T11_reentry")
    interval = result.interval
    first = interval[interval["pass_id"] == 1]
    second = interval[interval["pass_id"] == 2]
    resolution = result.rig_configs[0].sensors["md_m"].resolution
    # The controller acts once per period: the first pass ends within two counts of
    # the depth sensor of the depth that was asked for.
    assert first["new_length_m"].sum() == pytest.approx(2.0, abs=2 * resolution)
    assert second["new_length_m"].sum() == pytest.approx(0.1, abs=2 * resolution)
    assert interval["new_length_m"].sum() == pytest.approx(2.1, abs=1e-9)
    again = second[second["to_md_m"] <= 2.0 + 1e-9]
    assert list(np.round(again["from_md_m"], 6)) == list(np.round(np.arange(20) * 0.1, 6))
    assert (again["new_length_m"] == 0.0).all()
    assert ((again["quality"] & BIT_REENTRY) > 0).all()
    assert ((again["quality"] & BIT_NON_DRILLING) > 0).all()
    assert (again["qfrac_reentry"] == 1.0).all()
    assert (again["t_valid_s"] == 0.0).all()
    assert (again["rop_m_s"] == 0.0).all()
    assert again["se_MPa"].isna().all()
    assert (again["state_main"] == "REENTRY").all()
    assert ((first["quality"] & BIT_REENTRY) == 0).all()
    last = second[second["from_md_m"] >= 2.0 - 1e-9].iloc[0]
    assert last["new_length_m"] > 0.099
    assert np.isfinite(last["se_MPa"])
    # The truth side: no rock was broken on the way back in.
    truth = result.interval_truth
    assert truth[truth["pass_id"] == 2]["rock_length_m"].iloc[:20].sum() == 0.0
    assert truth["rock_length_m"].sum() == pytest.approx(2.1, abs=2e-3)
    assert result.log["hole"]["end_reason"].iloc[0] == "planned_depth"


def test_t11_the_work_of_the_reentry_is_kept_apart() -> None:
    result = experiment("T11_reentry")
    rig = result.rig_configs[0]
    interval, sample = result.interval, result.log["sample"]
    again = interval[(interval["pass_id"] == 2) & (interval["to_md_m"] <= 2.0 + 1e-9)]
    assert (again[["work_axial_J", "work_rot_J", "work_impact_J"]] == 0.0).all().all()
    # The work of every re-entry sample from the measured channels (eqs. H1, W5).
    moving = sample[sample["state"] == "REENTRY"]
    period_s = 1.0 / rig.logger.time_rate_hz
    torque = (moving["p_rot_in"] - moving["p_rot_out"]) * rig.nominal.rotation.torque_per_pa
    torque -= rig.nominal_dyn.idle_torque_nm
    work_rot = (torque * moving["rpm"] * 2.0 * np.pi / 60.0 * period_s).sum()
    assert (moving["p_perc"] == 0.0).all()  # no percussion on the way in
    assert work_rot > 0.0
    assert again["work_lost_J"].sum() == pytest.approx(work_rot, rel=1e-9)
    # No lost work in the first pass.
    assert (interval[interval["pass_id"] == 1]["work_lost_J"] == 0.0).all()
    # The time of the re-entry is total time, not valid time.
    assert again["t_total_s"].sum() == pytest.approx(len(moving) * period_s, abs=1e-9)


def test_t11_states_and_passes_in_the_time_log() -> None:
    result = experiment("T11_reentry")
    key = ["hole_id", "pass_id", "t_s", "seq"]
    table = result.log["sample"].merge(result.truth["sample_truth"], on=key)
    order = table["state"].loc[table["state"].shift() != table["state"]].tolist()
    assert order == ["APPROACH", "DRILL", "POSITION", "REENTRY", "DRILL", "END"]
    assert list(table.groupby("state", sort=False)["pass_id"].first()) == [1, 1, 1, 2, 2]
    assert table["pass_id"].is_monotonic_increasing
    rig = result.rig_configs[0]
    back = table[table["state"] == "POSITION"].iloc[2:-1]
    speed = -np.diff(back["x_bit_m"]) * rig.logger.time_rate_hz
    assert speed == pytest.approx(rig.actual_dyn.retract_speed_m_s, rel=1e-6)
    moving = table[table["state"] == "REENTRY"].iloc[1:-1]
    speed = np.diff(moving["x_bit_m"]) * rig.logger.time_rate_hz
    assert speed == pytest.approx(rig.actual_dyn.approach_speed_m_s, rel=1e-6)
    # Nothing touches the bit and the bottom stays until the bit is back on it.
    away = table[table["state"].isin(["POSITION", "REENTRY"])].iloc[1:-1]
    assert (away["wob_true_N"] == 0.0).all()
    assert away["h_bottom_m"].nunique() == 1
    assert away["bottom_m"].nunique() == 1
    assert (away["rpm"] > 100).all()  # rotation and flushing stay on
    assert (away["water_q"] > 0).all()
    assert ((moving["quality"] & BIT_REENTRY) > 0).all()
    assert ((back["quality"] & BIT_REENTRY) == 0).all()
    event = result.log["event"]
    event = event[event["type"] == "reentry"].iloc[0]
    assert (event["source"], event["result"], event["pass_id"]) == ("operator", "done", 2)
    assert event["md_start_m"] == pytest.approx(2.0, abs=1e-3)
    assert event["t_end_s"] - event["t_start_s"] == pytest.approx(len(away) / 10, abs=0.5)
