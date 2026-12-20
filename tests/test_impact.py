"""Tests for the impact chain (docs/PHYSICS.md §4, eqs. W1 to W5), the hammer work of
the depth log and the rod connections of the quasi-static engine."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pytest

from mwd_sim import units
from mwd_sim.config import RodChangeConfig, Scenario
from mwd_sim.engine.quasi_static import RunResult, run_scenario
from mwd_sim.measurement.channels import hammer_work_j
from mwd_sim.mechanics import axial, impact

from .conftest import KIT_TOP_HAMMER, kit_raw
from .test_engine import percussive_raw

# ---------------------------------------------------------------------- functions


def test_blow_energy_of_the_rated_point() -> None:
    energy = float(impact.blow_energy_from_power_j(25.0e3, 93.0))
    assert energy == pytest.approx(268.817, abs=1e-3)  # about 269 J
    assert round(energy) == 269
    assert float(impact.impact_power_w(energy, 93.0)) == pytest.approx(25.0e3)


def test_indexing_reference() -> None:
    omega = float(units.rpm_to_rad_s(180.0))
    assert float(impact.index_angle_deg(omega, 93.0)) == pytest.approx(11.61, abs=0.005)
    assert float(impact.gauge_travel_m(0.045, omega, 93.0)) * 1e3 == pytest.approx(4.56, abs=0.005)
    assert np.isnan(impact.index_angle_deg(omega, 0.0))  # no blows: no value
    assert np.isnan(impact.gauge_travel_m(0.045, omega, 0.0))
    assert float(impact.index_angle_deg(0.0, 93.0)) == 0.0


def test_pressure_scaling_of_the_rated_point() -> None:
    pressure = np.array([0.0, 110e5, 220e5, 330e5])
    energy = impact.blow_energy_j(pressure, 268.8, 220e5)
    freq = impact.blow_freq_hz(pressure, 93.0, 220e5)
    assert energy == pytest.approx([0.0, 134.4, 268.8, 403.2])
    assert freq == pytest.approx([0.0, 93.0 / np.sqrt(2.0), 93.0, 93.0 * np.sqrt(1.5)])
    power = impact.impact_power_w(energy, freq)
    assert power[1] / power[2] == pytest.approx(0.5**1.5)
    assert float(impact.blow_energy_j(-1e5, 268.8, 220e5)) == 0.0


def test_rod_transfer_steps_at_every_joint() -> None:
    md = np.array([1.0, 3.99, 4.0, 7.65, 7.66, 12.0])
    joints = axial.rod_joints(md, 4.0, 3.66)
    assert joints.tolist() == [0, 0, 1, 1, 2, 3]
    # Joints only: a step of the joint efficiency at each connection.
    eta = impact.rod_transfer(md, joints, 0.0, 0.97)
    assert eta == pytest.approx(0.97 ** np.array([0, 0, 1, 1, 2, 3]))
    # Attenuation along the rods only.
    assert impact.rod_transfer(md, 0, 0.01, 1.0) == pytest.approx(np.exp(-0.01 * md))
    both = impact.rod_transfer(10.0, 2, 0.01, 0.97)
    assert float(both) == pytest.approx(np.exp(-0.1) * 0.97**2)
    assert (np.diff(impact.rod_transfer(md, joints, 0.01, 0.97)) < 0).all()


def test_no_rod_losses_for_a_dth_hammer() -> None:
    md = np.array([1.0, 10.0, 30.0])
    joints = axial.rod_joints(md, 6.0, 6.0)
    assert impact.transfer_efficiency("DTH", md, joints, 0.01, 0.97).tolist() == [1.0, 1.0, 1.0]
    top = impact.transfer_efficiency("TH", md, joints, 0.01, 0.97)
    assert top == pytest.approx(impact.rod_transfer(md, joints, 0.01, 0.97))
    assert (top < 1.0).all()


def test_contact_efficiency_rises_with_the_bit_force() -> None:
    wob = np.array([-1.0e3, 0.0, 2.0e3, 4.0e3, 8.0e3, 4.0e4])
    eta = impact.contact_efficiency(wob, 0.9, 4.0e3)
    assert eta[0] == eta[1] == 0.0  # a floating bit absorbs nothing
    assert (np.diff(eta[1:]) > 0).all()
    assert eta[3] == pytest.approx(0.9 * (1.0 - np.exp(-1.0)))
    assert eta[-1] == pytest.approx(0.9, abs=1e-4) and (eta <= 0.9).all()
    assert impact.contact_efficiency(wob, 0.8, 0.0).tolist() == [0.8] * 6  # dependence off
    assert float(impact.absorbed_energy_j(200.0, 0.9, 0.5)) == pytest.approx(90.0)


# ----------------------------------------------------------- hammer work in the log


def top_hammer_rig(**entry: Any) -> Any:
    raw = kit_raw(equipment=[{**copy.deepcopy(KIT_TOP_HAMMER), **entry}])
    return Scenario.model_validate(raw).rig_configs()[0]


def test_hammer_work_from_the_measured_percussion_pressure() -> None:
    rig = top_hammer_rig()
    spec = rig.nominal.impact
    assert spec is not None
    assert spec.energy_rated_j == pytest.approx(25.0e3 / 93.0)
    pressure = np.array([spec.pressure_rated_pa, 0.5 * spec.pressure_rated_pa, np.nan])
    time_s = np.array([2.0, 2.0, 2.0])
    work = hammer_work_j(rig, {"p_perc": pressure}, time_s)
    assert work[0] == pytest.approx(25.0e3 * 2.0)  # rated power over the valid time
    assert work[1] == pytest.approx(25.0e3 * 0.5**1.5 * 2.0)
    assert np.isnan(work[2])  # dropped pressure: no value
    # An installed frequency channel replaces the frequency of eq. W5.
    measured = {"p_perc": pressure[:1], "freq_hz": np.array([80.0])}
    assert hammer_work_j(rig, measured, time_s[:1]) == pytest.approx(25.0e3 / 93.0 * 80.0 * 2.0)
    assert np.isnan(hammer_work_j(rig, {"rpm": np.array([100.0])}, time_s[:1])).all()


def test_no_hammer_work_for_dth_and_rotary() -> None:
    rotary = Scenario.model_validate(kit_raw()).rig_configs()[0]
    measured = {"p_perc": np.array([2.0e7]), "air_p": np.array([2.5e6])}
    assert np.isnan(hammer_work_j(rotary, measured, np.array([1.0]))).all()
    dth = top_hammer_rig(
        method="DTH",
        profile="DI650i_T3_MRH6",
        tool={"bit_d_mm": 115},
        control={"percussion_pressure_bar": 20, "feed_force_kn": 10, "rpm": 60},
    )
    assert dth.method == "DTH" and dth.nominal.impact is not None
    assert np.isnan(hammer_work_j(dth, measured, np.array([1.0]))).all()


# ------------------------------------------------------ rod connections (engine)


def rod_run(hammer: str) -> RunResult:
    raw = percussive_raw()
    raw["rigs"][0]["hammer"] = hammer
    cfg = Scenario.model_validate(raw)
    # Schema 2 form of the effect: a pause at each connection, no steps without advance.
    rod_change = RodChangeConfig(enabled=True, time_s=45.0, n_samples=0)
    effects = cfg.effects.model_copy(update={"rod_change": rod_change})
    return run_scenario(cfg.model_copy(update={"effects": effects}))


def test_top_hammer_loses_energy_in_steps_at_the_joints() -> None:
    result = rod_run("top")
    truth, log = result.interval_truth, result.interval
    depth = truth["from_md_m"].to_numpy()
    eta = truth["eta_transfer"].to_numpy()
    energy = truth["e_abs_J"].to_numpy()
    joints = np.floor((depth + 0.01) / 3.66)
    assert eta == pytest.approx(0.96**joints)
    assert sorted(set(np.round(eta, 6))) == pytest.approx([0.96**3, 0.96**2, 0.96, 1.0])
    # Homogeneous rock: the absorbed energy changes at the joints and nowhere else.
    change = np.flatnonzero(np.abs(np.diff(energy)) > 1e-9)
    assert len(change) == 3 and (np.diff(energy)[change] < 0).all()
    assert log["rod_count"].to_numpy().tolist() == (1 + joints).astype(int).tolist()

    # The controller knows the connections; the loss steps are truth, not geology.
    events = result.log["event"]
    changes = events[events["type"] == "rod_change"]
    assert changes["md_start_m"].tolist() == pytest.approx([3.66, 7.32, 10.98], abs=0.011)
    assert (changes["t_end_s"] - changes["t_start_s"]).tolist() == pytest.approx([45.0] * 3)
    truth_events = result.truth["event_truth"]
    assert truth_events["type"].tolist() == ["rod_joint_loss"] * 3
    assert truth_events["magnitude"].tolist() == pytest.approx([0.96, 0.96**2, 0.96**3])
    assert "rod_joint_loss" not in set(events["type"])

    # The pause is not drilling time: the rate over the valid time has no dip, and the
    # hole takes three pauses longer than its drilling time.
    hole = result.log["hole"].iloc[0]
    drilling_s = float((log["new_length_m"] / truth["rop_true_m_s"]).sum())
    assert hole["t_end_s"] - hole["t_start_s"] == pytest.approx(drilling_s + 3 * 45.0)
    assert (log["rop_m_s"] > 0).all()


def test_dth_has_no_steps() -> None:
    result = rod_run("dth")
    truth = result.interval_truth
    assert (truth["eta_transfer"] == 1.0).all()
    assert np.ptp(truth["e_abs_J"].to_numpy()) == pytest.approx(0.0, abs=1e-9)
    assert len(result.truth["event_truth"]) == 0
    assert "rod_change" not in set(result.log["event"]["type"])
