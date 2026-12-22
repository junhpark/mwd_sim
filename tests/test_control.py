"""Controller of the time-domain engine: PI loop (eq. K1), control modes, state machine
(docs/PHASE3.md, work item 6)."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pytest
import yaml
from pydantic import ValidationError

from mwd_sim.config import Scenario
from mwd_sim.contract.check import check_log
from mwd_sim.contract.writer import rig_truth_document
from mwd_sim.control.modes import MODES, ModeController
from mwd_sim.control.pi import PiLoop, bumpless_integral, pi_update
from mwd_sim.control.state_machine import (
    ANTI_JAM,
    APPROACH,
    COLLAR,
    DRILL,
    END,
    FAULT,
    LIMIT,
    ROD_CHANGE,
    STATES,
    StateMachine,
)
from mwd_sim.equipment.rig_config import assumed_defaults

from .conftest import KIT_ROTARY, KIT_TOP_HAMMER
from .test_time_domain import KEY, METHODS, run, samples, stall_raw, time_raw

TUNING: dict[str, float] = {k: float(v) for k, v in assumed_defaults()["ROTARY"]["control"].items()}
DT = 0.02

# ------------------------------------------------------------------------ PI loop


def test_pi_update_is_equation_k1() -> None:
    out, integral, side = pi_update(
        integral=2.0, out_last=10.0, target=5.0, measured=4.0, u_ff=10.0,
        kp=3.0, ki=4.0, kaw=0.5, low=0.0, high=100.0, max_step=100.0, dt_s=0.1,
    )  # fmt: skip
    assert out == pytest.approx(10.0 + 3.0 * 1.0 + 2.0)
    assert integral == pytest.approx(2.0 + 0.1 * 4.0 * 1.0)
    assert side == 0
    # Clipped: the back-calculation term pulls the integral back.
    out, integral, side = pi_update(2.0, 10.0, 5.0, 4.0, 10.0, 3.0, 4.0, 0.5, 0.0, 12.0, 100.0, 0.1)
    assert (out, side) == (12.0, 1)
    assert integral == pytest.approx(2.0 + 0.1 * (4.0 * 1.0 + 0.5 * (12.0 - 15.0)))
    # Rate limit: at most max_step away from the last output.
    out, _, side = pi_update(2.0, 10.0, 5.0, 4.0, 10.0, 3.0, 4.0, 0.5, 0.0, 100.0, 1.5, 0.1)
    assert (out, side) == (11.5, 0)


def test_the_integrator_does_not_wind_up_in_saturation() -> None:
    def held(kaw: float) -> tuple[float, int]:
        loop = PiLoop(kaw, DT)
        loop.reset(10.0, 1.0, 1.0, 10.0, 0.5)
        for _ in range(3000):  # one minute with an error that the output cannot remove
            loop.update(1.0, 0.0, 10.0, 0.5, 2.0, 5.0, 12.0, 1.0e9)
        wound = loop.integral
        periods = 0
        while loop.update(1.0, 1.5, 10.0, 0.5, 2.0, 5.0, 12.0, 1.0e9) >= 12.0:
            periods += 1
        return wound, periods

    wound, periods = held(kaw=2.0)
    # The integral settles where the back-calculation balances the error: K_i·e / K_aw
    # above the bound.
    assert wound == pytest.approx(12.0 - 10.0 - 0.5 + 2.0 * 1.0 / 2.0)
    assert periods < 1.0 / DT  # leaves the bound within a second
    wound_free, periods_free = held(kaw=0.0)
    assert wound_free == pytest.approx(2.0 * 60.0, rel=1e-6)
    assert periods_free > 50 * max(periods, 1)


def test_a_loop_that_takes_over_continues_from_the_last_output() -> None:
    integral = bumpless_integral(out_last=7.0, target=3.0, measured=1.0, u_ff=5.0, kp=2.0)
    out, _, _ = pi_update(integral, 7.0, 3.0, 1.0, 5.0, 2.0, 1.0, 0.0, 0.0, 100.0, 100.0, DT)
    assert out == pytest.approx(7.0)


# ------------------------------------------------------------------ control modes


def controller(mode: str, percussive: bool = False, **kwargs: Any) -> ModeController:
    kwargs.setdefault("rop_target_m_s", 0.02)
    kwargs.setdefault("rot_pressure_ref_pa", 100.0e5)
    return ModeController(mode, percussive, TUNING, DT, **kwargs)


FEED, OMEGA, PERC = 150.0e5, 9.0, 180.0e5


def test_constant_feed_passes_the_commands_through() -> None:
    modes = controller("const_feed_force")
    for active in (False, True, True):
        modes.update(FEED, OMEGA, PERC, 0.01, 8.0, 300.0e5, active)
        assert (modes.feed_pa, modes.omega_rad_s, modes.perc_pa) == (FEED, OMEGA, PERC)
        assert not modes.saturated


@pytest.mark.parametrize("percussive", [False, True])
def test_constant_rate_moves_the_feed_or_the_percussion(percussive: bool) -> None:
    modes = controller("const_rop", percussive)
    modes.update(FEED, OMEGA, PERC, 0.0, OMEGA, 0.0, False)  # collaring: loops at rest
    assert (modes.feed_pa, modes.perc_pa) == (FEED, PERC)
    for _ in range(500):  # the rate stays below the target: the output rises to its top
        modes.update(FEED, OMEGA, PERC, 0.015, OMEGA, 0.0, True)
    top = TUNING["output_max_fraction"]
    assert modes.saturated
    if percussive:
        assert (modes.feed_pa, modes.perc_pa) == (FEED, pytest.approx(top * PERC))
    else:
        assert (modes.feed_pa, modes.perc_pa) == (pytest.approx(top * FEED), PERC)
    assert modes.omega_rad_s == OMEGA
    for _ in range(1500):  # too fast: down to the bottom
        modes.update(FEED, OMEGA, PERC, 0.03, OMEGA, 0.0, True)
    bottom = TUNING["output_min_fraction"]
    moved = modes.perc_pa / PERC if percussive else modes.feed_pa / FEED
    assert moved == pytest.approx(bottom) and modes.saturated


def test_a_pressure_limit_replaces_the_top_of_the_output() -> None:
    modes = controller("const_rop", percussive=True, perc_max_pa=200.0e5)
    for _ in range(500):
        modes.update(FEED, OMEGA, PERC, 0.015, OMEGA, 0.0, True)
    assert modes.perc_pa == 200.0e5 and modes.saturated


def test_constant_rpm_raises_the_flow_command_by_the_droop() -> None:
    modes = controller("const_rpm")
    droop = 0.3  # rad/s lost under load, whatever the command
    speed = OMEGA - droop
    for _ in range(500):
        modes.update(FEED, OMEGA, PERC, 0.02, speed, 0.0, True)
        speed = modes.omega_rad_s - droop
    assert speed == pytest.approx(OMEGA, rel=1e-6)
    assert modes.omega_rad_s == pytest.approx(OMEGA + droop, rel=1e-6)
    assert (modes.feed_pa, modes.perc_pa) == (FEED, PERC) and not modes.saturated


def test_rotation_pressure_feed_lowers_the_feed_and_never_raises_it() -> None:
    modes = controller("rot_pressure_feed")
    for _ in range(300):  # rotation pressure below its reference: the feed stays
        modes.update(FEED, OMEGA, PERC, 0.02, OMEGA, 60.0e5, True)
        assert modes.feed_pa == FEED
    assert not modes.saturated
    # Rotation pressure proportional to the feed behind a lag of 0.15 s, above the
    # reference at full feed.
    dp_rot = 130.0e5
    lag = 1.0 - np.exp(-DT / 0.15)
    for _ in range(1000):
        modes.update(FEED, OMEGA, PERC, 0.02, OMEGA, dp_rot, True)
        assert modes.feed_pa <= FEED
        dp_rot += lag * (130.0e5 * modes.feed_pa / FEED - dp_rot)
    assert dp_rot == pytest.approx(100.0e5, rel=1e-3)
    assert modes.feed_pa == pytest.approx(FEED * 100.0 / 130.0, rel=1e-3)
    assert (modes.omega_rad_s, modes.perc_pa) == (OMEGA, PERC)


@pytest.mark.parametrize("first", MODES)
@pytest.mark.parametrize("second", MODES)
def test_the_outputs_do_not_jump_when_the_mode_changes(first: str, second: str) -> None:
    modes = controller(first)
    measured = (0.012, 8.2, 140.0e5)  # rate, speed, rotation pressure: all off target
    for _ in range(150):
        modes.update(FEED, OMEGA, PERC, *measured, True)
    before = (modes.feed_pa, modes.omega_rad_s, modes.perc_pa)
    modes.switch(second)
    modes.update(FEED, OMEGA, PERC, *measured, True)
    after = (modes.feed_pa, modes.omega_rad_s, modes.perc_pa)
    # Not more than the rate limit and one period of the loop away.
    step = TUNING["output_rate_per_s"] * DT
    for last, new, u_ff in zip(before, after, (FEED, OMEGA, PERC), strict=True):
        assert abs(new - last) <= 1.05 * step * u_ff


def test_modes_need_their_targets() -> None:
    with pytest.raises(ValueError, match="target rate"):
        ModeController("const_rop", False, TUNING, DT)
    with pytest.raises(ValueError, match="reference rotation pressure"):
        ModeController("rot_pressure_feed", False, TUNING, DT)
    with pytest.raises(ValueError, match="unknown control mode"):
        ModeController("auto", False, TUNING, DT)


# ------------------------------------------------------------------ state machine


class Recorder:
    def __init__(self) -> None:
        self.log: list[tuple[str, ...]] = []

    def machine(self, **kwargs: Any) -> StateMachine:
        defaults: dict[str, Any] = {
            "length_m": 10.0,
            "resolution_m": 1.0e-4,
            "dp_rot_limit_pa": 250.0e5,
            "torque_per_pa": 4.0e-4,
            "feed_speed_max_m_s": 0.1,
        }
        return StateMachine(
            TUNING,
            DT,
            **(defaults | kwargs),
            on_open=lambda kind: self.log.append(("open", kind)),
            on_close=lambda kind, result: self.log.append(("close", kind, result)),
            on_end=lambda reason: self.log.append(("end", reason)),
        )


def drilling(sm: StateMachine, bottom_m: float, periods: int = 1, **values: Any) -> None:
    """Controller periods with a healthy drilling picture unless values say otherwise."""
    v: dict[str, Any] = {
        "p_feed_pa": 150.0e5,
        "p_feed_cmd_pa": 150.0e5,
        "dp_rot_pa": 100.0e5,
        "omega_rad_s": 9.0,
        "omega_cmd_rad_s": 9.4,
        "rop_m_s": 0.02,
        "output_saturated": False,
    } | values
    for _ in range(periods):
        sm.update(bottom_m, **v)


def test_states_follow_the_table_of_the_data_contract() -> None:
    assert STATES[APPROACH] == "APPROACH" and STATES[END] == "END"
    assert [STATES[i] for i in (COLLAR, DRILL, LIMIT, ANTI_JAM, ROD_CHANGE, FAULT)] == [
        "COLLAR", "DRILL", "LIMIT", "ANTI_JAM", "ROD_CHANGE", "FAULT",
    ]  # fmt: skip


def test_approach_ends_when_the_feed_pressure_builds_up() -> None:
    rec = Recorder()
    sm = rec.machine(collar_m=0.5)
    drilling(sm, 0.0, 10, p_feed_pa=0.4 * 150.0e5)
    assert sm.state == APPROACH and sm.driving and not sm.regulating
    drilling(sm, 0.0, p_feed_pa=0.6 * 150.0e5)
    assert sm.state == COLLAR and rec.log == [("open", "collar")]
    drilling(sm, 0.49)
    assert sm.state == COLLAR and not sm.regulating
    drilling(sm, 0.5)
    assert sm.state == DRILL and sm.regulating
    assert rec.log[-1] == ("close", "collar", "")
    drilling(sm, 10.0)
    assert sm.state == END and sm.ended and sm.end_reason == "planned_depth"
    assert rec.log[-1] == ("end", "planned_depth")
    assert not sm.driving and not sm.rotating


def test_without_a_collar_the_contact_starts_drilling() -> None:
    sm = Recorder().machine()
    drilling(sm, 0.0)
    assert sm.state == DRILL


def test_limit_needs_its_entry_and_return_times() -> None:
    rec = Recorder()
    sm = rec.machine()
    drilling(sm, 0.0)
    enter = round(TUNING["limit_enter_s"] / DT)
    leave = round(TUNING["limit_exit_s"] / DT)
    drilling(sm, 1.0, enter - 1, output_saturated=True)
    assert sm.state == DRILL
    drilling(sm, 1.0)  # free for one period: the count starts again
    drilling(sm, 1.0, enter - 1, output_saturated=True)
    assert sm.state == DRILL
    drilling(sm, 1.0, output_saturated=True)
    assert sm.state == LIMIT and sm.limit_cause == "control_output"
    assert rec.log == [("open", "limit")]
    drilling(sm, 1.0, leave - 1)
    assert sm.state == LIMIT
    drilling(sm, 1.0, output_saturated=True)
    drilling(sm, 1.0, leave - 1)
    assert sm.state == LIMIT
    drilling(sm, 1.0)
    assert sm.state == DRILL and rec.log[-1] == ("close", "limit", "control_output")


@pytest.mark.parametrize(
    ("values", "cause"),
    [
        ({"dp_rot_pa": 0.99 * 250.0e5}, "torque"),
        ({"rop_m_s": 0.0985}, "feed_speed"),
        ({"dp_rot_pa": 200.0e5, "omega_rad_s": 9.0}, "rot_power"),
    ],
)
def test_drive_limits_are_read_from_the_sensors(values: dict[str, float], cause: str) -> None:
    rec = Recorder()
    sm = rec.machine(power_limit_w=200.0e5 * 4.0e-4 * 9.0)
    drilling(sm, 0.0)
    drilling(sm, 1.0, 100, **values)
    assert sm.state == LIMIT and sm.limit_cause == cause


def test_rod_change_pauses_and_comes_back_through_a_ramp() -> None:
    rec = Recorder()
    sm = rec.machine(first_rod_m=3.0, rod_m=1.5, rod_change_s=10.0)
    drilling(sm, 0.0)
    drilling(sm, 2.99)
    assert sm.state == DRILL and sm.rod_count == 1
    drilling(sm, 3.0)
    assert sm.state == ROD_CHANGE and not sm.driving and not sm.rotating
    drilling(sm, 3.0, round(10.0 / DT) - 1)
    assert sm.state == ROD_CHANGE and sm.rod_count == 1
    drilling(sm, 3.0)
    assert sm.state == DRILL and sm.rod_count == 2 and sm.next_joint_m == 4.5
    assert rec.log == [("open", "rod_change"), ("close", "rod_change", "rod_added")]
    assert sm.ramp == TUNING["ramp_start_fraction"] and not sm.regulating
    ramp = [sm.ramp]
    for _ in range(round(TUNING["ramp_s"] / DT)):
        drilling(sm, 3.0)
        ramp.append(sm.ramp)
    assert ramp[-1] == 1.0 and sm.regulating
    assert np.all(np.diff(ramp) > 0)


def test_rod_changes_without_a_pause_only_count() -> None:
    rec = Recorder()
    sm = rec.machine(rod_m=1.5, rod_change_s=None)
    drilling(sm, 0.0)
    drilling(sm, 1.5)
    assert sm.state == DRILL and sm.rod_count == 2 and rec.log == []


def test_a_jam_releases_the_feed_until_the_rotation_is_back() -> None:
    rec = Recorder()
    sm = rec.machine()
    drilling(sm, 0.0)
    jam = {"omega_rad_s": 0.5, "dp_rot_pa": 250.0e5}
    enter = round(TUNING["jam_enter_s"] / DT)
    drilling(sm, 1.0, enter - 1, **jam)
    assert sm.state in (DRILL, LIMIT)
    drilling(sm, 1.0, **jam)
    assert sm.state == ANTI_JAM and not sm.driving and sm.rotating
    assert sm.feed_scale == TUNING["jam_feed_factor"]
    settle = round(TUNING["jam_settle_s"] / DT)
    drilling(sm, 1.0, settle - 1, dp_rot_pa=10.0e5)
    assert sm.state == ANTI_JAM
    drilling(sm, 1.0, dp_rot_pa=10.0e5)
    assert sm.state == DRILL and sm.ramp == TUNING["ramp_start_fraction"]
    assert ("open", "anti_jam") in rec.log and rec.log[-1] == ("close", "anti_jam", "released")
    # The feed comes back slowly once the ramp is over.
    drilling(sm, 1.0, round(TUNING["ramp_s"] / DT) + 100)
    assert TUNING["jam_feed_factor"] < sm.feed_scale < 1.0


def test_a_low_speed_without_rotation_pressure_is_not_a_jam() -> None:
    sm = Recorder().machine()
    drilling(sm, 0.0)
    drilling(sm, 1.0, 500, omega_rad_s=0.5, dp_rot_pa=50.0e5)
    assert sm.state == DRILL


def test_repeated_jams_without_progress_end_in_a_fault() -> None:
    rec = Recorder()
    sm = rec.machine()
    drilling(sm, 0.0)
    jam = {"omega_rad_s": 0.5, "dp_rot_pa": 250.0e5}
    jams = 0
    for _ in range(100_000):
        if sm.ended:
            break
        before = sm.state
        if sm.state == ANTI_JAM:
            drilling(sm, 1.0, dp_rot_pa=10.0e5)
        else:
            drilling(sm, 1.0, **jam)
        jams += before != ANTI_JAM and sm.state == ANTI_JAM
    assert sm.state == FAULT and sm.end_reason == "fault"
    assert jams == round(TUNING["jam_max_attempts"])
    assert rec.log[-1] == ("end", "fault")


def test_a_rotation_that_does_not_come_back_is_a_fault() -> None:
    sm = Recorder().machine()
    drilling(sm, 0.0)
    jam = {"omega_rad_s": 0.5, "dp_rot_pa": 250.0e5}
    drilling(sm, 1.0, round((TUNING["jam_enter_s"] + TUNING["jam_timeout_s"]) / DT) - 1, **jam)
    assert sm.state == ANTI_JAM
    drilling(sm, 1.0, **jam)
    assert sm.state == FAULT


# ----------------------------------------------------------------- in the engine


def mode_raw(equipment: dict[str, Any], length_m: float = 2.0, **control: Any) -> dict[str, Any]:
    raw = time_raw(equipment, length_m)
    raw["equipment"][0]["control"] |= control
    return raw


@pytest.mark.parametrize("method", METHODS)
def test_constant_rpm_gives_the_rate_of_the_quasi_static_engine(method: str) -> None:
    """With the head speed held at its command, the steady rate is that of the
    quasi-static engine, which takes the command as the speed."""
    raw = mode_raw(METHODS[method], 2.0, mode="const_rpm")
    timed = run(raw)
    static_raw = copy.deepcopy(raw)
    static_raw["engine"]["kind"] = "quasi_static"
    del static_raw["equipment"][0]["control"]["mode"]
    static = run(static_raw)
    both = static.interval_truth.merge(
        timed.interval_truth, on=KEY, suffixes=("_static", "_timed"), validate="one_to_one"
    )
    both = both[both["from_md_m"] >= 0.5]
    for column in ("rop_true_m_s", "wob_true_N"):
        ratio = both[f"{column}_timed"] / both[f"{column}_static"]
        assert ratio.to_numpy() == pytest.approx(1.0, abs=0.005), column
    sample = samples(timed)
    steady = sample[(sample["state"] == "DRILL") & (sample["bottom_m"] > 0.5)]
    command = timed.rig_configs[0].control["rot_speed_rad_s"]
    assert steady["rot_speed_true_rad_s"].to_numpy() == pytest.approx(command, rel=2e-3)
    # The flow command is above the set speed by the droop of the drive.
    assert (steady["rpm_cmd"] > steady["rpm"]).all()


def test_the_controller_reads_delayed_sensor_values() -> None:
    def response(delay_s: float) -> np.ndarray:
        raw = mode_raw(KIT_ROTARY, 0.3, mode="const_rpm")
        raw["equipment"][0]["sensors"] = {"delay_s": {"rpm": delay_s}}
        raw["logging"]["time_rate_hz"] = 50.0
        sample = samples(run(raw))
        contact = sample.index[sample["state"] == "DRILL"][0]
        return sample["rpm_cmd"].to_numpy()[contact : contact + 100]

    direct, delayed = response(0.0), response(0.4)
    command = 90.0
    # Both loops raise the flow command above the set speed (droop). The loop that
    # reads old values keeps pushing after the speed is back and overshoots.
    assert direct[-1] > command and delayed[-1] > command
    assert np.all(np.diff(direct) >= -1e-9)
    assert delayed.max() > direct.max() + 0.5
    assert np.max(np.abs(direct - delayed)) > 0.5


def test_rotation_pressure_feed_in_the_engine() -> None:
    base = run(mode_raw(KIT_ROTARY, 1.5))
    steady = base.interval[base.interval["from_md_m"] >= 0.5]
    dp_base = float((steady["p_rot_in"] - steady["p_rot_out"]).mean())
    # A reference above the rotation pressure of this rock changes nothing ...
    high = run(mode_raw(KIT_ROTARY, 1.5, mode="rot_pressure_feed", rot_pressure_bar=300))
    assert high.interval["rop_m_s"].to_numpy() == pytest.approx(base.interval["rop_m_s"].to_numpy())
    # ... one below it makes the loop take feed away until the pressure is the reference.
    ref_pa = 0.8 * dp_base
    low = run(mode_raw(KIT_ROTARY, 1.5, mode="rot_pressure_feed", rot_pressure_bar=ref_pa / 1.0e5))
    held = low.interval[low.interval["from_md_m"] >= 0.75]
    assert (held["p_rot_in"] - held["p_rot_out"]).to_numpy() == pytest.approx(ref_pa, rel=5e-3)
    reference = steady[steady["from_md_m"] >= 0.75]
    assert (held["p_feed_A"].to_numpy() < 0.95 * reference["p_feed_A"].to_numpy()).all()
    assert (held["rop_m_s"].to_numpy() < reference["rop_m_s"].to_numpy()).all()


def test_anti_jam_carries_the_stalled_hole_to_its_depth() -> None:
    raw = stall_raw(limits=True, anti_jam=True)
    raw["engine"]["max_hole_time_s"] = 900.0
    result = run(raw)
    assert result.log["hole"]["end_reason"].iloc[0] == "planned_depth"
    events = result.log["event"]
    jams = events[events["type"] == "anti_jam"]
    assert len(jams) >= 2 and (jams["result"] == "released").all()
    assert (jams["md_start_m"] >= 1.0).all() and (jams["md_end_m"] == jams["md_start_m"]).all()
    assert events["type"].iloc[-1] == "end"
    sample = samples(result)
    jammed = sample[sample["state"] == "ANTI_JAM"]
    assert (jammed["quality"].astype(int) & 32 == 32).all()
    assert (jammed["feed_cmd"] == 0).all() and (jammed["rpm_cmd"] > 0).all()
    assert (jammed["rop_m_s"] == 0).all()
    # After the jams the feed is lower than before them and the bit turns again.
    late = sample[(sample["state"] == "DRILL") & (sample["bottom_m"] > 1.2)]
    early = sample[(sample["state"] == "DRILL") & (sample["bottom_m"].between(0.5, 0.9))]
    assert late["feed_cmd"].max() < 0.8 * early["feed_cmd"].min()
    assert late["rpm"].median() > 60.0
    assert result.interval_truth["rock_length_m"].sum() == pytest.approx(1.5, abs=0.005)
    report = check_log(result.log)
    assert [f for f in report.findings if f.severity == "error"] == []


def test_a_jam_that_the_feed_cannot_clear_ends_in_a_fault() -> None:
    raw = stall_raw(limits=True, anti_jam=True)
    # No relief: every jam leaves the whole feed command.
    raw["equipment"][0]["control"]["tuning"] = {"jam_feed_factor": 1.0, "jam_max_attempts": 3}
    result = run(raw)
    assert result.log["hole"]["end_reason"].iloc[0] == "fault"
    events = result.log["event"]
    assert events["type"].tolist()[-2:] == ["fault", "end"]
    assert (events["type"] == "anti_jam").sum() == 4
    assert samples(result)["state"].iloc[-1] == "FAULT"
    assert result.interval_truth["rock_length_m"].sum() < 1.1


def test_control_coefficients_are_written_to_the_truth_side() -> None:
    raw = mode_raw(KIT_TOP_HAMMER, 0.5, tuning={"ramp_s": 2.0})
    cfg = Scenario.model_validate(raw)
    (rig,) = cfg.rig_configs()
    assert rig.tuning["ramp_s"] == 2.0 and rig.tuning["limit_enter_s"] == TUNING["limit_enter_s"]
    document = yaml.safe_load(yaml.safe_dump(rig_truth_document([rig])))[rig.config_id]
    assert document["control"]["ramp_s"] == 2.0
    assert set(document["control"]) == set(TUNING)


def test_control_settings_are_checked() -> None:
    raw = mode_raw(KIT_ROTARY, 1.0, mode="const_rop")
    with pytest.raises(ValidationError, match="rop_m_per_min"):
        Scenario.model_validate(raw)
    raw = mode_raw(KIT_ROTARY, 1.0, mode="rot_pressure_feed")
    with pytest.raises(ValidationError, match="rot_pressure_bar"):
        Scenario.model_validate(raw)
    raw = mode_raw(KIT_ROTARY, 1.0, tuning={"jam_entry_s": 1.0})
    with pytest.raises(ValidationError, match=r"control\.tuning has unknown coefficients"):
        Scenario.model_validate(raw)
    for control, where in (
        ({"mode": "const_rpm"}, "control.mode"),
        ({"tuning": {"ramp_s": 2.0}}, "control.tuning"),
        ({"rop_m_per_min": 1.0}, "control.rop_m_per_min"),
    ):
        raw = mode_raw(KIT_ROTARY, 1.0, **control)
        raw["engine"]["kind"] = "quasi_static"
        with pytest.raises(ValidationError, match=rf"equipment\[0\]\.{where}"):
            Scenario.model_validate(raw)
