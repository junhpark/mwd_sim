"""Time-domain engine: axial contact and drilling (docs/PHASE3.md, work item 3)."""

from __future__ import annotations

import copy
import json
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import yaml

from mwd_sim import units
from mwd_sim.config import Scenario
from mwd_sim.contract.check import check_log
from mwd_sim.contract.writer import write_run
from mwd_sim.engine import RunResult, run_scenario
from mwd_sim.engine.time_domain import HoleRun, build_plan, drive_gain_nm_s
from mwd_sim.interaction import make_model

from .conftest import KIT_ROTARY, KIT_TOP_HAMMER, SCENARIO_DIR, kit_raw

KEY = ["hole_id", "pass_id", "from_md_m", "to_md_m"]
KIT_DTH: dict[str, Any] = {
    "config_id": "D1-A",
    "method": "DTH",
    "tool": {"bit_d_mm": 115},
    "control": {"percussion_pressure_bar": 24, "feed_pressure_bar": 60, "rpm": 40},
    "limits": {"torque_max_nm": 5000},
}
METHODS = {"rotary": KIT_ROTARY, "top_hammer": KIT_TOP_HAMMER, "dth": KIT_DTH}


def hole(length_m: float) -> dict[str, Any]:
    return {
        "type": "hole_list",
        "holes": [{"collar_m": [10.5, 10.5, 20.0], "theta_deg": 0, "length_m": length_m}],
    }


def time_raw(equipment: dict[str, Any], length_m: float = 3.0, **updates: Any) -> dict[str, Any]:
    """Uniform rock, one vertical hole, all effects off, time-domain engine with a time
    log."""
    entry = {**copy.deepcopy(equipment), "logger": {"log_mode": "time+depth"}}
    raw = kit_raw(equipment=[entry], pattern=hole(length_m), **updates)
    raw["engine"] = {**raw["engine"], "kind": "time_domain"}
    return raw


def run(raw: dict[str, Any]) -> RunResult:
    return run_scenario(Scenario.model_validate(raw), keep_steps=True)


def samples(result: RunResult) -> pd.DataFrame:
    """Time log and its truth side by side."""
    key = ["hole_id", "pass_id", "t_s", "seq"]
    return result.log["sample"].merge(result.truth["sample_truth"], on=key, validate="one_to_one")


@cache
def pair(method: str) -> tuple[RunResult, RunResult]:
    """The same hole in the time-domain engine and in the quasi-static engine at the
    head speed that the time-domain run really had.

    The head runs below its command by the droop of the drive (eq. H7), so the
    quasi-static engine, which takes the command as the speed, is run at the mean
    measured speed: that is the closed-form value at the actual speed.
    """
    raw = time_raw(METHODS[method])
    timed = run(raw)
    steady = timed.interval[timed.interval["from_md_m"] >= 0.5]
    static = copy.deepcopy(raw)
    static["engine"]["kind"] = "quasi_static"
    static["equipment"][0]["control"]["rpm"] = float(steady["rpm"].mean())
    return run(static), timed


# ----------------------------------------------------------------- against L0


@pytest.mark.parametrize("method", METHODS)
def test_steady_drilling_matches_the_quasi_static_engine(method: str) -> None:
    static, timed = pair(method)
    both = static.interval_truth.merge(
        timed.interval_truth, on=KEY, suffixes=("_static", "_timed"), validate="one_to_one"
    )
    assert len(both) == len(static.interval_truth) == len(timed.interval_truth)
    both = both[both["from_md_m"] >= 0.5]
    for column in ("rop_true_m_s", "wob_true_N", "torque_bit_true_Nm", "se_true_MPa"):
        ratio = both[f"{column}_timed"] / both[f"{column}_static"]
        assert ratio.to_numpy() == pytest.approx(1.0, abs=0.005), column
    # Rock truth and keys do not depend on the engine.
    for column in ("unit_name", "ucs_MPa", "void_frac"):
        assert both[f"{column}_timed"].equals(both[f"{column}_static"]), column


@pytest.mark.parametrize("method", METHODS)
def test_head_speed_is_below_its_command_by_the_droop(method: str) -> None:
    """Eq. H7: the steady speed loss is the load over ``K_h``."""
    _, timed = pair(method)
    (rig,) = timed.rig_configs
    dyn = rig.actual_dyn
    sample = samples(timed)
    steady = sample[(sample["state"] == "DRILL") & (sample["bottom_m"] > 0.5)]
    load = (
        steady["torque_bit_true_Nm"]
        + dyn.idle_torque_nm
        + dyn.wall_torque_nm_per_m * steady["h_bottom_m"]
    )
    gain = drive_gain_nm_s(rig)
    command = rig.control["rot_speed_rad_s"]
    expected = command - load / gain
    assert steady["rot_speed_true_rad_s"].to_numpy() == pytest.approx(expected.to_numpy(), rel=1e-4)
    assert (steady["rot_speed_true_rad_s"] < command).all()
    assert steady["torque_head_true_Nm"].to_numpy() == pytest.approx(load.to_numpy(), rel=1e-3)
    assert steady["rpm_cmd"].to_numpy() == pytest.approx(units.rad_s_to_rpm(command))


@pytest.mark.parametrize("method", METHODS)
def test_time_domain_output_passes_the_checker(method: str) -> None:
    _, timed = pair(method)
    report = check_log(timed.log)
    assert report.findings == ()
    assert report.quality_changed == 0
    assert set(timed.log) >= {"sample", "interval", "event", "hole"}
    assert set(timed.truth) >= {"sample_truth", "interval_truth", "event_truth"}
    assert (timed.log["hole"]["end_reason"] == "planned_depth").all()


def test_measured_and_true_tables_share_their_keys() -> None:
    _, timed = pair("top_hammer")
    assert timed.interval[KEY].equals(timed.interval_truth[KEY])
    sample, truth = timed.log["sample"], timed.truth["sample_truth"]
    key = ["hole_id", "pass_id", "t_s", "seq"]
    assert sample[key].equals(truth[key])
    assert sample["seq"].tolist() == list(range(1, len(sample) + 1))
    assert np.allclose(np.diff(sample["t_s"]), 0.1)
    # The time log has measured channels and no derived ones.
    assert {"p_feed_A", "p_perc", "freq_hz", "rpm"} <= set(sample.columns)
    assert not {"wob_N", "torque_bit_Nm", "se_MPa"} & set(sample.columns)
    assert sample["state"].iloc[0] == "APPROACH" and sample["state"].iloc[-1] == "END"
    assert sample["md_m"].iloc[0] < 0  # the bit starts above the collar


def test_energy_of_the_truth_table_is_the_integral_of_the_bit_power() -> None:
    for method in METHODS:
        _, timed = pair(method)
        truth = timed.interval_truth
        (totals,) = timed.steps.values()
        area = timed.rig_configs[0].bit_area_m2
        energy = (units.mpa_to_pa(truth["se_true_MPa"]) * area * truth["rock_length_m"]).sum()
        assert energy == pytest.approx(totals.energy_j, rel=1e-6), method
        assert truth["rock_length_m"].sum() == pytest.approx(totals.rock_length_m, rel=1e-9)
        # Measured side: the specific energy is the sum of the interval works.
        log = timed.interval
        works = log["work_axial_J"] + log["work_rot_J"]
        if method == "top_hammer":
            works = works + log["work_impact_J"]
        measured = units.mpa_to_pa(log["se_MPa"]) * log["volume_new_m3"]
        assert measured.to_numpy() == pytest.approx(works.to_numpy(), rel=1e-9)


def test_depth_mode_writes_no_time_log() -> None:
    raw = time_raw(KIT_TOP_HAMMER, 1.0)
    raw["equipment"][0]["logger"] = {"log_mode": "depth"}
    result = run(raw)
    assert "sample" not in result.log and "sample_truth" not in result.truth
    assert result.interval["t_valid_s"].isna().all()
    assert result.interval["t_total_s"].isna().all()
    assert (result.interval["rop_m_s"] > 0).all()
    assert check_log(result.log).findings == ()


# ------------------------------------------------------------------------ T01


def test_t01_in_the_time_domain_gives_the_same_force_difference() -> None:
    path = SCENARIO_DIR / "experiments" / "T01_attitude.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["engine"]["kind"] = "time_domain"
    truth = run(raw).interval_truth
    truth = truth[truth["from_md_m"] >= 0.5]
    wob = truth.groupby("hole_id")["wob_true_N"].median()
    for name, expected_kn in (("DOWN", 17.34), ("LEVEL", 15.38), ("UP", 13.42)):
        assert wob[name] / 1e3 == pytest.approx(expected_kn, abs=0.005)
    m_eff_kg = 4.0 * 47.5 + 10.0
    assert wob["DOWN"] - wob["UP"] == pytest.approx(2.0 * m_eff_kg * units.G_M_S2, rel=1e-4)


# ----------------------------------------------------------------------- void

VOID = {"type": "void", "center_m": [10.5, 10.5, 17.0], "radii_m": [1.5, 1.5, 0.5]}


@cache
def void_run() -> RunResult:
    """A rotary hole through a void between 2.5 and 3.5 m."""
    raw = time_raw(KIT_ROTARY, 5.0)
    raw["geology"]["features"] = [VOID]
    raw["effects"]["void"] = {"enabled": True}
    raw["effects"]["limits"] = {"enabled": True}
    return run(raw)


def test_a_void_is_an_opening() -> None:
    result = void_run()
    rig = result.rig_configs[0]
    both = result.interval.merge(result.interval_truth, on=KEY, validate="one_to_one")
    assert (both["void_frac"] > 0).sum() == 20
    inside = both[(both["from_md_m"] >= 2.6) & (both["to_md_m"] <= 3.45)]
    outside = both[(both["to_md_m"] <= 2.4) & (both["from_md_m"] >= 0.5)]
    # No contact: no bit force, and the bit moves at the speed limit of the feed.
    assert (inside["wob_true_N"] == 0).all()
    assert (inside["rock_length_m"] == 0).all()
    assert inside["se_true_MPa"].isna().all()
    assert inside["rop_m_s"].to_numpy() == pytest.approx(rig.limits.feed_speed_max_m_s, rel=0.02)
    # The logger cannot tell the free advance from drilling.
    assert inside["new_length_m"].to_numpy() == pytest.approx(0.05)
    assert inside["p_feed_A"].max() < 0.5 * outside["p_feed_A"].min()
    # Rock was only broken outside the opening; the bit stops a contact deflection
    # short of the plan (docs/PHASE3.md).
    assert both["rock_length_m"].sum() == pytest.approx(5.0 - 1.0, abs=0.005)
    assert both["new_length_m"].sum() == pytest.approx(5.0, abs=1e-9)


def test_contact_loss_and_regain_are_truth_events() -> None:
    result = void_run()
    events = result.truth["event_truth"]
    loss = events[events["type"] == "contact_loss"].iloc[0]
    regain = events[events["type"] == "contact_regain"].iloc[0]
    assert (loss["md_start_m"], loss["md_end_m"]) == pytest.approx((2.5, 3.5))
    assert loss["cause"] == regain["cause"] == "void"
    assert regain["md_start_m"] == pytest.approx(3.5, abs=1e-3)
    assert "contact_loss" not in set(result.log["event"]["type"])
    # The force after the regain stays close to the steady value.
    (totals,) = result.steps.values()
    steady = result.interval_truth["wob_true_N"].iloc[-10:].mean()
    assert totals.force_max_n < 1.5 * steady
    sample = result.truth["sample_truth"]
    flight = sample[(sample["x_bit_m"] > 2.6) & (sample["x_bit_m"] < 3.4)]
    assert len(flight) > 50 and (flight["wob_true_N"] == 0).all()


# ---------------------------------------------------------- numerics and seeds


@pytest.mark.parametrize("method", ["rotary", "top_hammer"])
def test_halving_the_time_step_changes_little(method: str) -> None:
    raw = time_raw(METHODS[method], 3.0)
    raw["geology"]["features"] = [VOID]
    raw["effects"] |= {
        "void": {"enabled": True},
        "limits": {"enabled": True},
        "collar": {"enabled": True},
        "bit_wear": {"enabled": True},
    }
    totals = []
    for dt in (0.005, 0.0025):
        raw["engine"]["dt_s"] = dt
        (one,) = run(raw).steps.values()
        totals.append(one)
    coarse, fine = totals
    assert fine.steps > 1.9 * coarse.steps
    assert fine.time_s == pytest.approx(coarse.time_s, rel=0.005)
    assert fine.energy_j == pytest.approx(coarse.energy_j, rel=0.005)
    assert fine.rock_length_m == pytest.approx(coarse.rock_length_m, rel=0.005)


def test_same_seed_gives_identical_files(tmp_path: Path) -> None:
    raw = time_raw(KIT_TOP_HAMMER, 1.5)
    raw["effects"] |= {
        "control_variation": {"enabled": True},
        "collar": {"enabled": True},
        "bit_wear": {"enabled": True},
    }
    files: list[dict[str, bytes]] = []
    for name in ("a", "b"):
        write_run(run(raw), tmp_path / name)
        found = sorted((tmp_path / name).rglob("*.csv"))
        files.append({p.relative_to(tmp_path / name).as_posix(): p.read_bytes() for p in found})
    assert files[0] == files[1]
    assert {"log/sample.csv", "truth/sample_truth.csv", "log/interval.csv"} <= set(files[0])
    other = copy.deepcopy(raw)
    other["seeds"] = {"geology": 1, "operation": 5}
    write_run(run(other), tmp_path / "c")
    assert (tmp_path / "c/log/sample.csv").read_bytes() != files[0]["log/sample.csv"]


def test_same_commands_as_the_quasi_static_engine() -> None:
    """With the same seed both engines read the same command path by depth."""
    raw = time_raw(KIT_ROTARY, 2.0)
    raw["effects"]["control_variation"] = {"enabled": True}
    static = copy.deepcopy(raw)
    static["engine"]["kind"] = "quasi_static"
    a = run(static).interval
    b = run(raw).interval
    both = a.merge(b, on=KEY, suffixes=("_static", "_timed"))
    both = both[both["from_md_m"] >= 0.5]
    assert both["p_feed_A_timed"].to_numpy() == pytest.approx(
        both["p_feed_A_static"].to_numpy(), rel=2e-3
    )
    assert both["p_feed_A_timed"].std() > 0


# ----------------------------------------------------------------- collaring and API


def test_collar_and_end_are_events() -> None:
    raw = time_raw(KIT_TOP_HAMMER, 1.5)
    raw["effects"]["collar"] = {"enabled": True, "length_m": 0.5, "start_fraction": 0.5}
    result = run(raw)
    events = result.log["event"]
    assert events["type"].tolist() == ["collar", "end"]
    collar, end = events.iloc[0], events.iloc[1]
    assert collar["md_start_m"] == pytest.approx(0.0, abs=2e-3)
    assert collar["md_end_m"] == pytest.approx(0.5, abs=0.01)
    assert end["result"] == "planned_depth" and end["md_start_m"] == pytest.approx(1.5, abs=2e-3)
    sample = result.log["sample"]
    states = sample["state"].drop_duplicates().tolist()
    assert states == ["APPROACH", "COLLAR", "DRILL", "END"]
    # The ramp of the commands is in the time log.
    collaring = sample[sample["state"] == "COLLAR"]
    assert collaring["feed_cmd"].iloc[0] < 0.6 * sample["feed_cmd"].max()
    assert (result.interval["state_main"].iloc[:9] == "COLLAR").all()


def test_wear_grows_with_time_and_carries_over() -> None:
    raw = time_raw(KIT_TOP_HAMMER, 1.0)
    raw["pattern"]["holes"].append(
        {"collar_m": [12.5, 10.5, 20.0], "theta_deg": 0, "length_m": 1.0}
    )
    raw["effects"]["bit_wear"] = {"enabled": True}
    raw["equipment"][0]["assumed"] = {"wear": {"e_ref_mj": 5.0}}
    result = run(raw)
    wear = result.interval_truth["wear_w"].to_numpy()
    assert wear[0] < 5e-3 and np.all(np.diff(wear) > 0)
    assert result.truth["tool_truth"]["wear_w_end"].iloc[0] == pytest.approx(wear[-1], rel=0.05)
    eta = result.interval_truth["eta_wear"].to_numpy()
    assert eta == pytest.approx(np.exp(-wear), rel=1e-4)  # interval means


def test_hole_run_advances_in_pieces_and_calls_back() -> None:
    cfg = Scenario.model_validate(time_raw(KIT_TOP_HAMMER, 1.0))
    whole = run_scenario(cfg)

    from mwd_sim.drilling.pattern import generate_holes
    from mwd_sim.engine.run import ConfigState, HoleRngs
    from mwd_sim.geology.build import build_grid

    (rig,) = cfg.rig_configs()
    (planned,) = generate_holes(cfg.pattern, cfg.config_ids)
    grid = build_grid(cfg.geology, np.random.default_rng(0))
    rngs = HoleRngs.for_hole(cfg.seeds, planned.index)
    model = make_model(rig, cfg)
    samples: list[dict[str, Any]] = []
    closed: list[int] = []
    plan = build_plan(planned, grid, rig, model, cfg, rngs)
    hole_run = HoleRun(
        plan,
        rig,
        model,
        ConfigState(config_id=rig.config_id),
        cfg,
        rngs,
        on_sample=samples.append,
        on_interval=lambda row: closed.append(row.index),
    )
    t = 0.0
    while not hole_run.advance(t):
        t += 0.73
    out = hole_run.output()
    assert closed == list(range(20))
    assert len(samples) == len(out.sample)
    assert samples[-1]["state"] == "END"
    # Stepping in pieces gives the same tables as one batch run.
    pd.testing.assert_frame_equal(
        out.interval[["new_length_m", "p_feed_A"]].reset_index(drop=True),
        whole.interval[["new_length_m", "p_feed_A"]],
    )
    assert hole_run.advance(t + 10.0) is True


def test_rig_documents_hold_the_time_domain_values(tmp_path: Path) -> None:
    raw = time_raw(KIT_ROTARY, 0.5)
    raw["equipment"][0]["actual"] = {"contact": {"stiffness_kn_per_mm": 40.0}}
    write_run(run(raw), tmp_path)
    log = yaml.safe_load((tmp_path / "log/rig_config/R1-A.yaml").read_text(encoding="utf-8"))
    truth = yaml.safe_load((tmp_path / "truth/rig_truth.yaml").read_text(encoding="utf-8"))
    assert log["nominal"]["time_domain"]["contact_stiffness_n_per_m"] == pytest.approx(50e6)
    assert log["provenance"]["contact.stiffness_kn_per_mm"]["assumed"] is True
    actual = truth["R1-A"]["actual"]["time_domain"]
    assert actual["contact_stiffness_n_per_m"] == pytest.approx(40e6)
    assert truth["R1-A"]["control"]["valid_hold_s"] == 1.0
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["engine"] == "time_domain"


def test_time_domain_values_are_refused_by_the_quasi_static_engine() -> None:
    raw = kit_raw(equipment=[{**KIT_ROTARY, "assumed": {"contact": {"damping_ratio": 0.7}}}])
    with pytest.raises(ValueError, match=r"equipment\[0\]\.assumed\.contact\.damping_ratio"):
        Scenario.model_validate(raw)
    raw["engine"] = {**raw["engine"], "kind": "time_domain"}
    Scenario.model_validate(raw)


def test_speeds_above_the_feed_limit_are_an_error() -> None:
    raw = time_raw(KIT_ROTARY, 0.5)
    raw["equipment"][0]["assumed"] = {"feed": {"approach_speed_m_per_min": 500.0}}
    with pytest.raises(ValueError, match="approach_speed"):
        Scenario.model_validate(raw).rig_configs()


# ------------------------------------------------------------- rotation drive

HARD_BELOW_1M = {
    "units": {
        "soft": {"class": "medium", "ucs_mean_mpa": 100, "ucs_cv": 0.0},
        # The same strength, but cutting takes four times the torque (eq. M1).
        "tough": {
            "class": "hard",
            "ucs_mean_mpa": 100,
            "ucs_cv": 0.0,
            "coefficients": {"k_cut_mpa": 430},
        },
    },
    "layering": {
        "ref_point_m": [10, 10],
        "sequence": [{"unit": "soft", "thickness_m": 1.0}, {"unit": "tough"}],
    },
}


def stall_raw(limits: bool, anti_jam: bool = False) -> dict[str, Any]:
    raw = time_raw(KIT_ROTARY, 1.5)
    if not anti_jam:  # the controller never takes the stall for a jam
        raw["equipment"][0]["control"]["tuning"] = {"jam_enter_s": 1.0e9}
    raw["geology"] |= copy.deepcopy(HARD_BELOW_1M)
    raw["effects"]["limits"] = {"enabled": limits}
    raw["engine"]["max_hole_time_s"] = 150.0
    return raw


def test_a_torque_demand_above_the_limit_stalls_the_rotation() -> None:
    result = run(stall_raw(limits=True))
    (rig,) = result.rig_configs
    hole = result.log["hole"].iloc[0]
    assert hole["end_reason"] == "stopped"
    assert hole["t_end_s"] - hole["t_start_s"] == pytest.approx(150.0)
    events = result.log["event"]
    assert events["type"].tolist() == ["limit", "end"]
    assert events["result"].tolist() == ["torque", "stopped"]

    sample = samples(result)
    stalled = sample[sample["t_s"] > 130.0].iloc[:-1]
    assert (stalled["rot_speed_true_rad_s"] == 0).all() and (stalled["rpm"] == 0).all()
    assert (stalled["rop_true_m_s"] == 0).all()
    assert stalled["h_bottom_m"].max() < 1.05
    # The pressure difference stays at the value of the torque limit; no rotary power.
    torque = (stalled["p_rot_in"] - stalled["p_rot_out"]) * rig.actual.rotation.torque_per_pa
    count_nm = rig.sensors["p_rot_in"].resolution * rig.actual.rotation.torque_per_pa
    assert torque.to_numpy() == pytest.approx(12000.0, abs=0.51 * count_nm)  # quantized
    assert (stalled["torque_head_true_Nm"] == 12000.0).all()
    # The bit only takes what the drive holds against the idle and wall torque.
    held = 12000.0 - rig.actual_dyn.idle_torque_nm - 10.0 * stalled["h_bottom_m"]
    assert stalled["torque_bit_true_Nm"].to_numpy() == pytest.approx(held.to_numpy())
    last = result.interval.iloc[-1]
    assert last["work_rot_J"] >= 0 and np.isfinite(last["work_lost_J"])
    assert last["t_total_s"] - last["t_valid_s"] > 30.0
    # The controller sees the head at its torque limit.
    assert result.interval["state_main"].iloc[-1] == "LIMIT"
    assert (stalled["quality"].astype(int) & 32 == 32).all()
    assert check_log(result.log).findings == ()


def test_without_drive_limits_the_same_hole_is_drilled() -> None:
    raw = stall_raw(limits=False)
    raw["engine"]["max_hole_time_s"] = 600.0
    result = run(raw)
    assert result.log["hole"]["end_reason"].iloc[0] == "planned_depth"
    truth = result.interval_truth
    tough = truth[truth["unit_name"] == "tough"].iloc[2:]
    assert (tough["torque_bit_true_Nm"] > 12000.0).all()
    # A higher torque means a larger droop of the head speed.
    log = result.interval
    assert log["rpm"].iloc[-1] < log["rpm"].iloc[10] - 3.0


def test_derived_torque_holds_the_wall_torque() -> None:
    """The derived bit torque is the head torque less the nominal idle torque: it
    differs from the true bit torque by the wall torque (eq. H7)."""
    raw = time_raw(KIT_ROTARY, 3.0)
    raw["equipment"][0]["assumed"] = {"string": {"wall_torque_nm_per_m": 200.0}}
    result = run(raw)
    both = result.interval.merge(result.interval_truth, on=KEY)
    both = both[both["from_md_m"] >= 0.5]
    depth = 0.5 * (both["from_md_m"] + both["to_md_m"])
    difference = both["torque_bit_Nm"] - both["torque_bit_true_Nm"]
    assert difference.to_numpy() == pytest.approx((200.0 * depth).to_numpy(), abs=3.0)
    # An actual idle torque that the site does not know stays in the derived channel too.
    raw["equipment"][0]["actual"] = {"rotation": {"idle_torque_nm": 500.0}}
    other = run(raw)
    shifted = other.interval["torque_bit_Nm"] - result.interval["torque_bit_Nm"]
    assert shifted.iloc[20:].to_numpy() == pytest.approx(300.0, abs=3.0)


def test_drives_follow_their_commands_with_a_lag() -> None:
    """After the hold at the end of the hole the pressures do not drop at once (eq. H6)."""
    raw = time_raw(KIT_TOP_HAMMER, 0.3)
    raw["equipment"][0]["logger"]["time_rate_hz"] = 100.0
    result = run(raw)
    sample = result.log["sample"]
    end = sample[sample["state"] == "END"]
    assert len(end) == 1
    drilling = sample[sample["state"] == "DRILL"]
    p_last = drilling["p_perc"].iloc[-1]
    assert 0.0 < end["p_perc"].iloc[0] < p_last
    assert 0.0 < end["rpm"].iloc[0] < drilling["rpm"].iloc[-1]
