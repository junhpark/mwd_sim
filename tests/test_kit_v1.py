"""Tests for the ``kit_v1`` interaction models, the rock mapping and the specific
energy (docs/PHYSICS.md §7, §9, reference values of §13), and the way the quasi-static
engine uses them."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pytest

from mwd_sim import units
from mwd_sim.config import RockMapConfig, Scenario, UnitCoefficients
from mwd_sim.engine.quasi_static import RunResult, run_scenario
from mwd_sim.geology.grid import RockSamples
from mwd_sim.interaction import BitLoad, ToolState
from mwd_sim.interaction import percussive_kit_v1 as perc
from mwd_sim.interaction import rotary_kit_v1 as rot
from mwd_sim.interaction.energy import (
    area_m2,
    depth_per_blow_m,
    depth_per_rev_m,
    mse_rot_pa,
    se_bin_pa,
    se_perc_pa,
)
from mwd_sim.interaction.percussive_kit_v1 import PercussiveKitModel
from mwd_sim.interaction.rock_map import default_coefficients, map_coefficients
from mwd_sim.interaction.rotary_kit_v1 import RotaryKitModel

from .conftest import KIT_TOP_HAMMER, kit_raw

KEY = ["hole_id", "pass_id", "from_md_m", "to_md_m"]


def samples(ucs_mpa: list[float], unit_id: list[int] | None = None) -> RockSamples:
    n = len(ucs_mpa)
    return RockSamples(
        md_m=np.arange(n) * 0.01,
        unit_id=np.zeros(n, dtype=int) if unit_id is None else np.asarray(unit_id),
        ucs_pa=units.mpa_to_pa(np.asarray(ucs_mpa, dtype=float)),
        abrasivity=np.full(n, 0.4),
        fracture_index=np.zeros(n),
        is_void=np.zeros(n, dtype=bool),
    )


def run(raw: dict[str, Any]) -> RunResult:
    return run_scenario(Scenario.model_validate(raw), keep_steps=True)


def top_hammer_raw(**updates: Any) -> dict[str, Any]:
    raw = kit_raw(**updates)
    raw["equipment"] = [copy.deepcopy(KIT_TOP_HAMMER)]
    for name, value in updates.get("entry", {}).items():
        raw["equipment"][0][name] = value
    raw.pop("entry", None)
    return raw


# ------------------------------------------------------------- specific energy (§7)


def test_area_reference() -> None:
    assert area_m2(0.20) == pytest.approx(0.031416, abs=1e-6)
    assert area_m2(0.20, 0.10) == pytest.approx(np.pi * (0.04 - 0.01) / 4)
    for bad in ((0.1, 0.1), (0.1, 0.2), (0.0, 0.0), (0.1, -0.01)):
        with pytest.raises(ValueError, match="diameters"):
            area_m2(*bad)


def test_rotary_specific_energy_reference() -> None:
    # §13, S2: D 0.20 m, 100 kN, 4 kN.m, 90 rpm, 0.010 m/s.
    area = area_m2(0.20)
    omega = units.rpm_to_rad_s(90.0)
    assert 4000.0 * omega == pytest.approx(37_699.11, abs=0.01)
    mse = mse_rot_pa(100e3, 4000.0, omega, np.array([0.010, 0.005, 0.0, -0.001]), area)
    assert units.pa_to_mpa(mse[0]) == pytest.approx(123.18310, abs=1e-5)
    assert units.pa_to_mpa(mse[1]) == pytest.approx(243.18310, abs=1e-5)
    assert np.isnan(mse[2:]).all()  # no advance: blank, never a large number
    assert depth_per_rev_m(0.010, omega) * 1e3 == pytest.approx(6.6667, abs=1e-4)


def test_specific_energy_is_blank_below_the_resolvable_rate() -> None:
    area = area_m2(0.20)
    omega = units.rpm_to_rad_s(90.0)
    mse = mse_rot_pa(100e3, 4000.0, omega, np.array([1e-5, 1e-3]), area, v_min_m_s=1e-4)
    assert np.isnan(mse[0])
    assert np.isfinite(mse[1])


def test_percussive_specific_energy() -> None:
    area = area_m2(0.045)
    v = 0.0292373525
    # Only the impact part: (E_bit.f) / (A.v) recovers S_break / (1 - E_thr / E_abs).
    se = se_perc_pa(0.0, 0.0, 0.0, 110.0, 93.0, v, area)
    assert units.pa_to_mpa(se) == pytest.approx(200.0 * 110.0 / 100.0, rel=1e-6)
    full = se_perc_pa(10e3, 100.0, units.rpm_to_rad_s(150.0), 110.0, 93.0, v, area)
    assert full == pytest.approx(se + 10e3 / area + 100.0 * units.rpm_to_rad_s(150.0) / (area * v))
    assert np.isnan(se_perc_pa(10e3, 100.0, 15.0, 110.0, 93.0, 0.0, area))


def test_interval_specific_energy_blank_rules() -> None:
    work = np.array([1000.0, 1000.0, -5.0, np.nan, 0.0])
    volume = np.array([1e-3, 0.0, 1e-3, 1e-3, 1e-3])
    se = se_bin_pa(work, volume)
    assert se[0] == pytest.approx(1.0e6)
    assert np.isnan(se[1:4]).all()
    assert se[4] == 0.0


def test_depth_per_revolution_and_blow() -> None:
    assert depth_per_blow_m(0.03, 93.0) == pytest.approx(0.03 / 93.0)
    assert np.isnan(depth_per_blow_m(0.03, 0.0))
    assert np.isnan(depth_per_rev_m(0.03, 0.0))


# ------------------------------------------------------------------ rock map (§9.3)


def test_default_rock_map() -> None:
    k = default_coefficients(np.array([100e6]), np.array([0.4]), 0.20, RockMapConfig())
    assert k.f0_n[0] == pytest.approx(20e3)
    assert k.f_ref_n[0] == pytest.approx(200e3)
    assert k.k_cut_pa[0] == pytest.approx(108e6)
    assert k.s_break_pa[0] == pytest.approx(200e6)
    assert k.e_threshold_j[0] == pytest.approx(0.001 * 100e6 * 0.20**3)
    assert k.i_abr[0] == 0.4


def test_unit_coefficients_replace_the_mapping_for_their_unit_only() -> None:
    rock = samples([100.0, 100.0, 100.0], unit_id=[0, 1, 1])
    given = [UnitCoefficients(), UnitCoefficients(s_break_mpa=400.0, f0_kn=0.0)]
    k = map_coefficients(rock, 0.045, RockMapConfig(), given)
    assert k.s_break_pa.tolist() == pytest.approx([200e6, 400e6, 400e6])
    assert k.f0_n.tolist() == pytest.approx([0.005 * 100e6 * 0.045**2, 0.0, 0.0])
    # What is not given keeps the mapping.
    assert k.e_threshold_j.tolist() == pytest.approx([0.001 * 100e6 * 0.045**3] * 3)
    assert k.k_cut_pa.tolist() == pytest.approx([108e6] * 3)


# ---------------------------------------------------------------- rotary, eq. M1


def test_rotary_reference() -> None:
    # §13, M1: D 0.20 m, WOB 100 kN, 90 rpm, UCS 100 MPa.
    model = RotaryKitModel()
    load = BitLoad(wob_n=np.array([100e3]), rot_speed_rad_s=units.rpm_to_rad_s(90.0))
    out = model.respond(samples([100.0]), load, ToolState(bit_d_m=0.20))
    x = rot.load_ratio(100e3, 20e3, 200e3)
    assert float(x) == pytest.approx(0.4)
    assert float(rot.penetration_per_rev_m(x, 0.020, 1.0, 0.5)) * 1e3 == pytest.approx(
        6.6667, abs=1e-4
    )
    assert out.rop_m_s[0] == pytest.approx(0.010)
    assert out.torque_req_nm[0] == pytest.approx(4000.0)
    assert out.params["f0_N"][0] == pytest.approx(20e3)
    assert out.params["k_cut_MPa"][0] == pytest.approx(108.0)
    # The specific energy of the model at this point is the S2 example.
    mse = mse_rot_pa(100e3, out.torque_req_nm, load.rot_speed_rad_s, out.rop_m_s, area_m2(0.20))
    assert units.pa_to_mpa(mse[0]) == pytest.approx(123.1831, abs=1e-4)


def test_rotary_rate_falls_with_strength() -> None:
    model = RotaryKitModel()
    load = BitLoad(wob_n=np.full(4, 150e3), rot_speed_rad_s=units.rpm_to_rad_s(90.0))
    out = model.respond(samples([50.0, 100.0, 150.0, 250.0]), load, ToolState(bit_d_m=0.229))
    assert (np.diff(out.rop_m_s) < 0).all()


def test_rotary_no_advance_below_the_threshold_force() -> None:
    model = RotaryKitModel()
    omega = units.rpm_to_rad_s(90.0)
    load = BitLoad(wob_n=np.array([10e3, 20e3, 20.1e3]), rot_speed_rad_s=omega)
    out = model.respond(samples([100.0] * 3), load, ToolState(bit_d_m=0.20))
    assert out.rop_m_s[:2].tolist() == [0.0, 0.0]
    assert out.rop_m_s[2] > 0
    # Rolling friction still needs torque, and the specific energy is blank.
    assert out.torque_req_nm[0] == pytest.approx(0.04 * 10e3 * 0.10)
    mse = mse_rot_pa(load.wob_n, out.torque_req_nm, omega, out.rop_m_s, area_m2(0.20))
    assert np.isnan(mse[:2]).all()
    assert np.isfinite(mse[2])


def test_rotary_no_advance_without_rotation() -> None:
    load = BitLoad(wob_n=np.array([100e3]), rot_speed_rad_s=0.0)
    out = RotaryKitModel().respond(samples([100.0]), load, ToolState(bit_d_m=0.20))
    assert out.rop_m_s[0] == 0.0


def test_penetration_per_revolution_saturates() -> None:
    x = np.array([0.0, 0.1, 1.0, 10.0, 1e3, 1e6])
    d_rev = rot.penetration_per_rev_m(x, 0.020, 1.0, 0.5)
    assert d_rev[0] == 0.0
    assert (np.diff(d_rev) > 0).all()
    assert (d_rev < 0.020 / 0.5).all()
    assert d_rev[-1] == pytest.approx(0.040, rel=1e-5)
    # Efficiencies scale it.
    assert rot.penetration_per_rev_m(1.0, 0.020, 1.0, 0.5, 0.8, 0.5) == pytest.approx(
        0.4 * float(d_rev[2])
    )


# ------------------------------------------------------- percussive, eqs. M2 and M3


def m2_model(**coefficients: float) -> PercussiveKitModel:
    values = {"s_break_mpa": 200.0, "e_threshold_j": 10.0} | coefficients
    return PercussiveKitModel(
        config=PercussiveKitModel().config.model_copy(update={"g_index": False}),
        unit_coefficients=(UnitCoefficients(**values),),
    )


def m2_load(e_abs_j: float = 110.0, rpm: float = 150.0, n: int = 1) -> BitLoad:
    return BitLoad(
        wob_n=np.full(n, 10e3),
        rot_speed_rad_s=np.full(n, units.rpm_to_rad_s(rpm)),
        impact_energy_j=np.full(n, e_abs_j),
        impact_freq_hz=np.full(n, 93.0),
    )


def test_percussive_reference() -> None:
    # §13, M2: D 45 mm, 93 Hz, E_abs 110 J, E_threshold 10 J, S_break 200 MJ/m3.
    tool = ToolState(bit_d_m=0.045)
    out = m2_model().respond(samples([100.0]), m2_load(), tool)
    assert out.rop_m_s[0] * 60.0 == pytest.approx(1.754241, abs=1e-6)
    doubled = m2_model(s_break_mpa=400.0).respond(samples([100.0]), m2_load(), tool)
    assert doubled.rop_m_s[0] * 60.0 == pytest.approx(0.877121, abs=1e-6)
    # Half the tool efficiency gives the same rate as twice the breaking resistance.
    worn = m2_model().respond(samples([100.0]), m2_load(), ToolState(bit_d_m=0.045, eta_wear=0.5))
    assert worn.rop_m_s[0] == pytest.approx(doubled.rop_m_s[0])
    assert out.params["s_break_MPa"][0] == pytest.approx(200.0)
    assert out.params["e_threshold_J"][0] == pytest.approx(10.0)


def test_percussive_no_advance_below_the_threshold_energy() -> None:
    tool = ToolState(bit_d_m=0.045)
    for e_abs in (0.0, 5.0, 10.0):
        out = m2_model().respond(samples([100.0]), m2_load(e_abs_j=e_abs), tool)
        assert out.rop_m_s[0] == 0.0
    assert m2_model().respond(samples([100.0]), m2_load(10.5), tool).rop_m_s[0] > 0


def test_percussive_no_advance_without_rotation() -> None:
    tool = ToolState(bit_d_m=0.045)
    for model in (m2_model(), PercussiveKitModel()):
        out = model.respond(samples([100.0]), m2_load(rpm=0.0), tool)
        assert out.rop_m_s[0] == 0.0


def test_percussive_rate_falls_with_strength() -> None:
    model = PercussiveKitModel()  # default mapping, indexing on
    out = model.respond(
        samples([50.0, 100.0, 150.0, 250.0]), m2_load(n=4), ToolState(bit_d_m=0.045)
    )
    assert (np.diff(out.rop_m_s) < 0).all()


def test_index_factor_peaks_at_the_optimum_travel() -> None:
    d = 0.045
    s = np.array([0.0, 0.05 * d, 0.10 * d, 0.15 * d, np.inf])
    g = perc.index_factor(s, 0.10 * d, 0.07 * d)
    assert g[2] == 1.0
    assert g[1] == pytest.approx(g[3])
    assert 0 < g[0] < g[1] < 1
    assert g[4] == 0.0


def test_percussive_torque() -> None:
    # Eq. M3: mu_perc.WOB.D / 2 (+ wall torque).
    assert float(perc.bit_torque_nm(10e3, 0.045, 0.5)) == pytest.approx(112.5)
    assert float(perc.bit_torque_nm(10e3, 0.045, 0.5, 20.0)) == pytest.approx(132.5)
    out = m2_model().respond(samples([100.0, 300.0]), m2_load(n=2), ToolState(bit_d_m=0.045))
    assert out.torque_req_nm.tolist() == pytest.approx([112.5, 112.5])


def test_percussive_model_needs_the_impact() -> None:
    load = BitLoad(wob_n=np.array([10e3]), rot_speed_rad_s=10.0)
    with pytest.raises(ValueError, match="absorbed blow energy"):
        PercussiveKitModel().respond(samples([100.0]), load, ToolState(bit_d_m=0.045))


# --------------------------------------------------------------------------- engine


def test_engine_rotary_matches_the_model() -> None:
    result = run(kit_raw())
    log, truth = result.interval, result.interval_truth
    wob = truth["wob_true_N"].to_numpy()
    omega = units.rpm_to_rad_s(90.0)
    x = rot.load_ratio(wob, 0.005 * 100e6 * 0.229**2, 0.05 * 100e6 * 0.229**2)
    v = rot.penetration_rate_m_s(omega, rot.penetration_per_rev_m(x, 0.020, 1.0, 0.5))
    assert truth["rop_true_m_s"].to_numpy() == pytest.approx(v, rel=1e-3)
    assert log["rop_m_s"].to_numpy() == pytest.approx(truth["rop_true_m_s"].to_numpy())
    assert truth["f0_N"].to_numpy() == pytest.approx(0.005 * 100e6 * 0.229**2)
    assert truth["k_cut_MPa"].to_numpy() == pytest.approx(108.0)
    assert "air_p" not in log.columns  # a pneumatic operating point is not modelled yet
    assert log["work_impact_J"].isna().all()


def test_engine_top_hammer_channels_and_truth() -> None:
    result = run(top_hammer_raw())
    log, truth = result.interval, result.interval_truth
    for channel in ("p_perc", "freq_hz", "p_feed_A", "p_feed_B", "p_rot_in", "p_rot_out", "rpm"):
        assert log[channel].notna().all(), channel
    assert log["p_perc"].to_numpy() == pytest.approx(180e5)
    assert truth["s_break_MPa"].to_numpy() == pytest.approx(200.0)
    assert truth["e_threshold_J"].to_numpy() == pytest.approx(0.001 * 100e6 * 0.045**3)
    assert (truth["eta_contact"] > 0).all() and (truth["eta_contact"] < 0.9).all()
    # A single-pass string grows with depth: the transfer efficiency falls (eq. W2).
    assert (np.diff(truth["eta_transfer"]) < 0).all()
    assert (np.diff(truth["rop_true_m_s"]) < 0).all()
    # The depth log has the output of the hammer, the truth the energy at the bit.
    assert (log["se_MPa"] > truth["se_true_MPa"]).all()


def test_engine_dth_channels() -> None:
    raw = top_hammer_raw(
        entry={
            "profile": None,
            "method": "DTH",
            "tool": {"bit_d_mm": 115},
            "control": {"percussion_pressure_bar": 20, "feed_pressure_bar": 60, "rpm": 40},
            "limits": {"torque_max_nm": 5000},
        }
    )
    result = run(raw)
    log, truth = result.interval, result.interval_truth
    assert log["air_p"].to_numpy() == pytest.approx(20e5 + units.ATM_PA)
    assert "p_perc" not in log.columns and "freq_hz" not in log.columns
    assert log["work_impact_J"].isna().all()
    # The piston is at the bottom of the hole: nothing is lost along the string.
    assert truth["eta_transfer"].to_numpy() == pytest.approx(1.0)
    assert (truth["rop_true_m_s"] > 0).all()


def test_engine_energy_balance() -> None:
    """Interval works add up to the specific energy times the new volume."""
    for raw in (kit_raw(), top_hammer_raw()):
        result = run(raw)
        log, truth = result.interval, result.interval_truth
        works = log[["work_axial_J", "work_rot_J", "work_impact_J"]].sum(axis=1, min_count=1)
        balance = units.mpa_to_pa(log["se_MPa"]) * log["volume_new_m3"]
        assert works.to_numpy() == pytest.approx(balance.to_numpy(), rel=1e-9)
        # Truth side: axial, rotary and absorbed impact work of the interval.
        area = result.rig_configs[0].bit_area_m2
        time_s = log["new_length_m"] / truth["rop_true_m_s"]
        omega = units.rpm_to_rad_s(log["rpm"])
        work = truth["wob_true_N"] * log["new_length_m"] + truth["torque_bit_true_Nm"] * (
            omega * time_s
        )
        if "e_abs_J" in truth.columns and truth["e_abs_J"].notna().any():
            work = work + truth["e_abs_J"] * log["freq_hz"] * time_s
        expected = work / (area * log["new_length_m"])
        assert np.asarray(units.mpa_to_pa(truth["se_true_MPa"])) == pytest.approx(
            expected.to_numpy(), rel=2e-3
        )


def test_engine_rate_falls_in_the_stronger_layer() -> None:
    raw = kit_raw()
    raw["geology"]["units"]["strong"] = raw["geology"]["units"]["rock"] | {"ucs_mean_mpa": 200}
    raw["geology"]["layering"]["sequence"] = [
        {"unit": "rock", "thickness_m": 6},
        {"unit": "strong"},
    ]
    result = run(raw)
    view = result.interval.merge(result.interval_truth, on=KEY)
    upper = view[view["unit_name"] == "rock"]
    lower = view[view["unit_name"] == "strong"]
    assert len(upper) and len(lower)
    assert lower["rop_m_s"].max() < upper["rop_m_s"].min()
    assert lower["se_MPa"].min() > upper["se_MPa"].max()


def test_engine_no_advance_below_the_threshold_force() -> None:
    raw = kit_raw()
    raw["geology"]["units"]["rock"]["coefficients"] = {"f0_kn": 500}
    result = run(raw)
    log, truth = result.interval, result.interval_truth
    assert (truth["rop_true_m_s"] == 0).all()
    assert (log["new_length_m"] == 0).all()
    assert log["se_MPa"].isna().all() and truth["se_true_MPa"].isna().all()


def test_engine_torque_limit_lowers_the_bit_force() -> None:
    free = kit_raw()
    free["effects"]["limits"] = {"enabled": True}
    limited = copy.deepcopy(free)
    limited["equipment"][0]["limits"]["torque_max_nm"] = 4000
    a, b = run(free), run(limited)
    assert (a.interval_truth["torque_bit_true_Nm"] > 4000).all()
    truth = b.interval_truth
    assert truth["torque_bit_true_Nm"].to_numpy() == pytest.approx(4000.0, rel=1e-6)
    assert (truth["wob_true_N"] < a.interval_truth["wob_true_N"]).all()
    assert (truth["rop_true_m_s"] < a.interval_truth["rop_true_m_s"]).all()
    assert (truth["state_true"] == "LIMIT").all()
    assert (b.interval["qfrac_control_intervention"] == 1.0).all()
    # The feed pressure that the log shows is the lowered one.
    assert (b.interval["p_feed_A"] < a.interval["p_feed_A"]).all()


def test_engine_wear_grows_and_slows_the_bit() -> None:
    raw = kit_raw()
    raw["effects"]["bit_wear"] = {"enabled": True, "bit_life_m": 1000, "bit_life_spread": 0}
    raw["equipment"][0]["assumed"] = {"wear": {"e_ref_mj": 100.0}}
    result = run(raw)
    truth = result.interval_truth
    wear = truth["wear_w"].to_numpy()
    assert wear[0] > 0 and (np.diff(wear) > 0).all()
    assert truth["eta_wear"].to_numpy() == pytest.approx(np.exp(-wear), rel=1e-3)
    tool = result.truth["tool_truth"].iloc[0]
    assert tool["wear_w_end"] > wear[-1]
    assert tool["eta_wear_end"] == pytest.approx(np.exp(-tool["wear_w_end"]))
    # Eq. C4 for the first interval: dw = k_w.I_abr.P_contact.dt / E_ref.
    log = result.interval
    first = truth.iloc[0]
    time_s = log["new_length_m"].iloc[0] / first["rop_true_m_s"]
    power = first["wob_true_N"] * first["rop_true_m_s"] + first[
        "torque_bit_true_Nm"
    ] * units.rpm_to_rad_s(90.0)
    assert truth["wear_w"].iloc[1] - wear[0] == pytest.approx(
        1.0 * 0.5 * power * time_s / 100e6, rel=2e-2
    )
    off = run(kit_raw())
    assert (off.interval_truth["wear_w"] == 0).all()
    assert (truth["rop_true_m_s"] < off.interval_truth["rop_true_m_s"]).all()


def test_engine_tool_efficiency_injection() -> None:
    raw = kit_raw()
    raw["effects"]["injections"] = [
        {"type": "tool_efficiency", "from_md_m": 5.0, "to_md_m": 7.0, "factor": 0.5}
    ]
    result = run(raw)
    truth = result.interval_truth
    inside = (truth["from_md_m"] >= 5.0) & (truth["to_md_m"] <= 7.0)
    assert truth.loc[inside, "eta_wear"].to_numpy() == pytest.approx(0.5)
    assert truth.loc[~inside, "eta_wear"].to_numpy() == pytest.approx(1.0)
    plain = run(kit_raw()).interval_truth
    # Half the efficiency: half the penetration per revolution (the bit force changes
    # slightly with depth, so compare interval by interval).
    assert truth.loc[inside, "rop_true_m_s"].to_numpy() == pytest.approx(
        0.5 * plain.loc[inside, "rop_true_m_s"].to_numpy()
    )
    assert truth.loc[~inside, "rop_true_m_s"].to_numpy() == pytest.approx(
        plain.loc[~inside, "rop_true_m_s"].to_numpy()
    )
    # Rock truth and wear state are not touched.
    assert truth["ucs_MPa"].equals(plain["ucs_MPa"])
    assert (truth["wear_w"] == 0).all()


def test_injection_applies_to_its_configuration_only() -> None:
    raw = kit_raw()
    second = copy.deepcopy(raw["equipment"][0]) | {"config_id": "R2-A"}
    raw["equipment"].append(second)
    raw["pattern"]["holes"] = [
        {"collar_m": [10.5, 10.5, 20.0], "length_m": 6.0, "config_id": "R1-A"},
        {"collar_m": [12.5, 10.5, 20.0], "length_m": 6.0, "config_id": "R2-A"},
    ]
    raw["effects"]["injections"] = [
        {
            "type": "tool_efficiency",
            "from_md_m": 0.0,
            "to_md_m": 6.0,
            "factor": 0.25,
            "config_id": "R2-A",
        }
    ]
    result = run(raw)
    view = result.interval.merge(result.interval_truth, on=KEY)
    assert view.loc[view["config_id"] == "R1-A", "eta_wear"].to_numpy() == pytest.approx(1.0)
    assert view.loc[view["config_id"] == "R2-A", "eta_wear"].to_numpy() == pytest.approx(0.25)


def test_kit_scenario_without_rpm_is_rejected() -> None:
    raw = top_hammer_raw()
    del raw["equipment"][0]["control"]["rpm"]
    with pytest.raises(ValueError, match="control.rpm is required for kit_v1"):
        Scenario.model_validate(raw)


def test_kit_runs_are_reproducible() -> None:
    raw = top_hammer_raw()
    raw["effects"]["sensor_noise"] = {"enabled": True}
    raw["effects"]["control_variation"] = {"enabled": True}
    a, b = run(raw), run(copy.deepcopy(raw))
    assert a.interval.equals(b.interval)
    assert a.interval_truth.equals(b.interval_truth)
