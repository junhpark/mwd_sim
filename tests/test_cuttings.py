"""Cuttings, clearing and wear in the time-domain engine, and the operating script
(docs/PHASE3.md, work item 8; docs/PHYSICS.md §6)."""

from __future__ import annotations

import copy
from math import exp
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from mwd_sim.config import EffectsConfig, Scenario
from mwd_sim.contract.check import check_log
from mwd_sim.engine import RunResult
from mwd_sim.engine import step as st
from mwd_sim.mechanics import cuttings as cu

from .conftest import KIT_ROTARY, KIT_TOP_HAMMER
from .test_time_domain import KEY, KIT_DTH, run, samples, time_raw

# ----------------------------------------------------------------- pure functions


def test_reference_values_c2_and_c3() -> None:
    """docs/PHYSICS.md §13: inflow 1.2 kg/s, τ_clear 2 s, enough capacity, M_ref 48 kg."""
    inflow, tau, m_ref, dt = 1.2, 2.0, 48.0, 0.005
    m_cut = 0.0
    for _ in range(8000):  # 40 s
        m_cut, _ = cu.residue_step(m_cut, inflow, tau, 1.0e9, dt)
    assert m_cut == pytest.approx(2.4, rel=1e-6)
    assert cu.outflow_kg_s(m_cut, tau, 1.0e9) == pytest.approx(inflow, rel=1e-6)  # eq. C2
    assert cu.clearing_efficiency(m_cut, m_ref) == pytest.approx(0.952, abs=5e-4)  # eq. C3
    assert cu.clearing_efficiency(0.0, m_ref) == 1.0


def test_one_step_is_the_exact_solution_below_the_capacity() -> None:
    m_new, out = cu.residue_step(3.0, 0.5, 2.0, 100.0, 0.1)
    decay = exp(-0.1 / 2.0)
    assert m_new == pytest.approx(3.0 * decay + 0.5 * 2.0 * (1.0 - decay))
    assert 3.0 + 0.5 * 0.1 - out == pytest.approx(m_new, rel=1e-14)
    # The step does not depend on how the time is cut.
    half, out_a = cu.residue_step(3.0, 0.5, 2.0, 100.0, 0.05)
    half, out_b = cu.residue_step(half, 0.5, 2.0, 100.0, 0.05)
    assert half == pytest.approx(m_new, rel=1e-13)
    assert out_a + out_b == pytest.approx(out, rel=1e-13)


def test_the_capacity_limits_the_outflow() -> None:
    m_new, out = cu.residue_step(3.0, 0.5, 2.0, 0.2, 0.1)  # M/τ = 1.5 kg/s > capacity
    assert out == pytest.approx(0.2 * 0.1)
    assert m_new == pytest.approx(3.0 + (0.5 - 0.2) * 0.1)
    assert cu.outflow_kg_s(3.0, 2.0, 0.2) == 0.2
    # Without a return flow nothing leaves the hole.
    m_new, out = cu.residue_step(3.0, 0.5, 2.0, 0.0, 0.1)
    assert (m_new, out) == (pytest.approx(3.05), 0.0)


def test_the_residue_never_goes_below_zero_and_mass_is_kept() -> None:
    rng = np.random.default_rng(3)
    m_cut = made = left = 0.0
    for _ in range(20_000):
        inflow = float(rng.choice([0.0, rng.uniform(0.0, 2.0)]))
        capacity = float(rng.choice([0.0, rng.uniform(0.0, 3.0), 1.0e9]))
        m_cut, out = cu.residue_step(m_cut, inflow, 1.5, capacity, 0.005)
        assert m_cut >= 0.0
        assert out >= 0.0
        made += inflow * 0.005
        left += out
    assert made - left - m_cut == pytest.approx(0.0, abs=1e-9 * made)


def test_capacity_and_debris_torque() -> None:
    assert cu.generation_kg_s(2700.0, 0.01, 0.01) == pytest.approx(0.27)  # eq. C1
    assert cu.capacity_kg_s(3.0, 20.0, 40.0) == pytest.approx(1.5)  # eq. C7
    assert cu.capacity_kg_s(3.0, 20.0, 40.0, 0.5) == pytest.approx(0.75)
    assert cu.capacity_kg_s(3.0, 0.0, 40.0) == 0.0
    assert cu.debris_torque_nm(200.0, 15.0, 30.0) == pytest.approx(100.0)  # eq. C8


def test_the_step_function_integrates_like_the_pure_function() -> None:
    """``engine.step.idle_step`` carries cuttings out with the same rule."""
    c = [0.0] * st.N_CONST
    c[st.C_DT], c[st.C_KIND] = 0.005, st.ROTARY
    c[st.C_LAG_FEED] = c[st.C_LAG_PERC] = 1.0
    c[st.C_K_HEAD], c[st.C_INERTIA], c[st.C_T_MAX] = 1.0e3, 1.0, float("inf")
    c[st.C_M_REF], c[st.C_CUT_TAU] = 30.0, 2.0
    c[st.C_CUT_DECAY] = cu.decay_factor(0.005, 2.0)
    for capacity in (1.0e9, 0.4, 0.0):
        s, u, o = [0.0] * st.N_STATE, [0.0] * st.N_INPUT, [0.0] * st.N_OUTPUT
        s[st.S_M_CUT] = expected = 5.0
        u[st.U_CAPACITY] = capacity
        for _ in range(500):
            st.idle_step(s, u, c, o)
            expected, out = cu.residue_step(expected, 0.0, 2.0, capacity, 0.005)
            assert s[st.S_M_CUT] == pytest.approx(expected, rel=1e-12)
            assert o[st.O_M_OUT] == pytest.approx(out, rel=1e-9, abs=1e-15)
        assert o[st.O_ETA_CLEAR] == pytest.approx(cu.clearing_efficiency(expected, 30.0))


# ------------------------------------------------------------------------ engine


def cuttings_raw(equipment: dict[str, Any], length_m: float = 1.0, **updates: Any) -> dict:
    raw = time_raw(equipment, length_m, **updates)
    raw["effects"]["cuttings"] = {"enabled": True}
    return raw


@pytest.mark.parametrize("equipment", [KIT_ROTARY, KIT_TOP_HAMMER, KIT_DTH])
def test_steady_residue_is_inflow_times_the_time_constant(equipment: dict[str, Any]) -> None:
    result = run(cuttings_raw(equipment, 1.5 if equipment is KIT_ROTARY else 1.0))
    rig = result.rig_configs[0]
    dyn = rig.actual_dyn
    assert dyn is not None
    truth = result.interval_truth
    steady = truth[truth["from_md_m"] >= truth["from_md_m"].max() - 0.2]
    inflow = 2700.0 * rig.bit_area_m2 * steady["rop_true_m_s"].mean()
    assert inflow < dyn.cut_capacity_kg_s  # the default capacity is not reached
    assert steady["m_cut_kg"].mean() == pytest.approx(inflow * dyn.cut_tau_s, rel=0.02)
    eta = cu.clearing_efficiency(steady["m_cut_kg"].mean(), dyn.cut_m_ref_kg)
    assert steady["eta_clear"].mean() == pytest.approx(eta, rel=1e-3)
    assert 0.8 < eta < 1.0


def test_cuttings_slow_the_hole_and_add_torque() -> None:
    off, on = run(time_raw(KIT_TOP_HAMMER, 1.0)), run(cuttings_raw(KIT_TOP_HAMMER))
    assert (off.interval_truth["eta_clear"] == 1.0).all()
    assert off.interval_truth["m_cut_kg"].isna().all()
    assert off.truth["sample_truth"]["m_cut_kg"].isna().all()
    a = off.interval_truth[off.interval_truth["from_md_m"] >= 0.5]
    b = on.interval_truth[on.interval_truth["from_md_m"] >= 0.5]
    ratio = b["rop_true_m_s"].mean() / a["rop_true_m_s"].mean()
    assert ratio == pytest.approx(b["eta_clear"].mean(), rel=0.01)
    dyn = on.rig_configs[0].actual_dyn
    assert dyn is not None
    debris = cu.debris_torque_nm(dyn.cut_torque_nm, b["m_cut_kg"].mean(), dyn.cut_m_ref_kg)
    extra = b["torque_bit_true_Nm"].mean() - a["torque_bit_true_Nm"].mean()
    assert extra == pytest.approx(debris, rel=0.02)


def test_the_density_of_the_rock_sets_the_mass() -> None:
    light = cuttings_raw(KIT_TOP_HAMMER)
    next(iter(light["geology"]["units"].values()))["density_kg_m3"] = 1350.0
    a, b = run(cuttings_raw(KIT_TOP_HAMMER)), run(light)
    made_a, made_b = (r.steps["H001"].cuttings_in_kg for r in (a, b))
    length_a, length_b = (r.steps["H001"].rock_length_m for r in (a, b))
    area = a.rig_configs[0].bit_area_m2
    assert made_a == pytest.approx(2700.0 * area * length_a, rel=1e-9)
    assert made_b == pytest.approx(1350.0 * area * length_b, rel=1e-9)


@pytest.mark.parametrize("equipment", [KIT_ROTARY, KIT_TOP_HAMMER, KIT_DTH])
def test_mass_balance_of_a_hole(equipment: dict[str, Any]) -> None:
    raw = cuttings_raw(equipment, 0.6)
    raw["effects"]["injections"] = [
        {"type": "clearing_capacity", "from_md_m": 0.2, "to_md_m": 0.4, "factor": 0.05}
    ]
    result = run(raw)
    totals = next(iter(result.steps.values()))
    assert totals.cuttings_in_kg > 0.0
    residual = totals.cuttings_in_kg - totals.cuttings_out_kg - totals.cuttings_left_kg
    assert abs(residual) <= 1e-9 * totals.cuttings_in_kg
    truth = result.truth["sample_truth"]
    assert (truth["m_cut_kg"] >= 0.0).all()
    assert (np.diff(truth["wear_w"]) >= 0.0).all()
    events = result.truth["event_truth"]
    loss = events[events["type"] == "clearing_loss"]
    assert list(loss["cause"]) == ["injected"]
    assert loss["magnitude"].iloc[0] == pytest.approx(0.05)


# ------------------------------------------------------------- operating script


def scripted(equipment: dict[str, Any], action: dict[str, Any], length_m: float = 0.6) -> dict:
    raw = cuttings_raw(equipment, length_m)
    raw["operation"] = {"actions": [{"hole_id": "H001", "at_md_m": 0.3, **action}]}
    return raw


def pause_view(result: RunResult, state: str) -> Any:
    table = samples(result)
    return table[table["state"] == state]


def test_flush_only_keeps_rotation_and_flushing() -> None:
    result = run(scripted(KIT_TOP_HAMMER, {"type": "flush_only", "duration_s": 6.0}))
    pause = pause_view(result, "FLUSH_ONLY")
    assert len(pause) == pytest.approx(60, abs=1)
    settled = pause.iloc[10:]
    assert (settled["water_q"] > 0.0).all()
    assert (settled["rpm"] > 0.9 * 180).all()
    assert (settled["p_perc"] == 0.0).all()
    assert (settled["wob_true_N"] == 0.0).all()
    assert (settled["rop_m_s"] == 0.0).all()
    assert settled["wear_w"].nunique() == 1
    assert settled["m_cut_kg"].iloc[-1] < 0.05 * pause["m_cut_kg"].iloc[0]
    assert settled["bottom_m"].nunique() == 1
    events = result.log["event"]
    flush = events[events["type"] == "flush_only"].iloc[0]
    assert flush["t_end_s"] - flush["t_start_s"] == pytest.approx(6.0)
    assert (flush["source"], flush["result"]) == ("operator", "done")
    assert flush["md_start_m"] == pytest.approx(0.3, abs=2e-3)
    assert result.log["hole"]["end_reason"].iloc[0] == "planned_depth"
    assert [f for f in check_log(result.log).findings if f.severity == "error"] == []


def test_dth_air_stays_on_while_flushing_only() -> None:
    result = run(scripted(KIT_DTH, {"type": "flush_only", "duration_s": 4.0}, 0.4))
    pause = pause_view(result, "FLUSH_ONLY").iloc[10:]
    drilling = pause_view(result, "DRILL")
    assert pause["air_p"].to_numpy() == pytest.approx(drilling["air_p"].iloc[30], rel=1e-3)
    assert (pause["air_q_ref"] > 0.0).all()
    assert (pause["e_abs_J"] == 0.0).all()  # no blow reaches the bit
    assert pause["m_cut_kg"].iloc[-1] < pause["m_cut_kg"].iloc[0]


def test_stop_switches_everything_off() -> None:
    result = run(scripted(KIT_ROTARY, {"type": "stop", "duration_s": 5.0}))
    pause = pause_view(result, "STOP").iloc[15:]
    assert (pause["rpm"] == 0.0).all()
    assert (pause["air_q_ref"] == 0.0).all()
    assert pause["m_cut_kg"].nunique() == 1  # nothing carries the cuttings out
    assert pause["m_cut_kg"].iloc[0] > 0.0
    events = result.log["event"]
    stop = events[events["type"] == "stop"].iloc[0]
    assert stop["t_end_s"] - stop["t_start_s"] == pytest.approx(5.0)
    assert stop["source"] == "operator"
    # The pause is total time, not valid time, and its work is lost work.
    both = result.interval.merge(result.interval_truth, on=KEY, validate="one_to_one")
    row = both[np.isclose(both["from_md_m"], 0.3)].iloc[0]
    assert 5.0 <= row["t_total_s"] - row["t_valid_s"] <= 5.0 + 1.5
    assert result.log["hole"]["end_reason"].iloc[0] == "planned_depth"


@pytest.mark.parametrize("reason", ["stopped", "fault", "data_loss"])
def test_an_aborted_hole_does_not_end_at_its_planned_depth(reason: str) -> None:
    result = run(scripted(KIT_TOP_HAMMER, {"type": "abort", "reason": reason}))
    assert result.log["hole"]["end_reason"].iloc[0] == reason
    assert result.interval["to_md_m"].max() <= 0.35 + 1e-9  # the interval of the stop
    events = result.log["event"]
    assert events[events["type"] == "end"]["result"].iloc[0] == reason
    faults = events[events["type"] == "fault"]
    if reason == "stopped":
        assert faults.empty
    else:
        assert list(faults["result"]) == ["operator" if reason == "fault" else reason]
    assert [f for f in check_log(result.log).findings if f.severity == "error"] == []


def test_actions_and_injections_are_checked() -> None:
    def bad(action: dict[str, Any], match: str) -> None:
        raw = cuttings_raw(KIT_TOP_HAMMER)
        raw["operation"] = {"actions": [action]}
        with pytest.raises(ValidationError, match=match):
            Scenario.model_validate(raw)

    bad({"type": "flush_only", "at_md_m": 0.3, "duration_s": 5}, "hole_id or config_id")
    bad({"type": "flush_only", "hole_id": "H001", "at_md_m": 0.3}, "needs duration_s")
    bad({"type": "abort", "hole_id": "H001", "at_md_m": 0.3, "reason": "bored"}, "reason")
    bad({"type": "stop", "config_id": "nobody", "at_md_m": 0.3, "duration_s": 5}, "config_id")
    # A hole that the pattern does not have is found when the holes are known.
    raw = scripted(KIT_TOP_HAMMER, {"type": "stop", "duration_s": 5.0})
    raw["operation"]["actions"][0]["hole_id"] = "H999"
    with pytest.raises(ValueError, match=r"operation\.actions\[0\]\.hole_id 'H999'"):
        run(raw)
    # The quasi-static engine has no operating script and no clearing capacity.
    for key, value in (
        ("operation", {"actions": [{"type": "stop", "hole_id": "H001", "at_md_m": 0.3,
                                    "duration_s": 5}]}),
        ("effects", {"injections": [{"type": "clearing_capacity", "from_md_m": 0.1,
                                     "to_md_m": 0.2, "factor": 0.5}]}),
    ):  # fmt: skip
        raw = copy.deepcopy(cuttings_raw(KIT_TOP_HAMMER))
        raw["engine"]["kind"] = "quasi_static"
        raw["equipment"][0].pop("logger")
        raw[key] = {**raw.get(key, {}), **value}
        with pytest.raises(ValidationError, match="only has a meaning in the time-domain"):
            Scenario.model_validate(raw)
    assert EffectsConfig().cuttings.enabled
    assert not EffectsConfig.all_disabled().cuttings.enabled
