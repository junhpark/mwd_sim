"""Tests for the axial force chain (docs/PHYSICS.md §2, eqs. A1 to A4) and the way
the quasi-static engine uses it."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from mwd_sim import units
from mwd_sim.config import Scenario
from mwd_sim.engine.quasi_static import RunResult, run_scenario
from mwd_sim.mechanics import axial

from .conftest import kit_raw

# Reference condition of docs/PHYSICS.md §13.
P_A, P_B = 100.0e5, 15.0e5
AREA_A, AREA_B = 20.0e-4, 12.0e-4
RATIO, EFFICIENCY, LOSS, DRAG, M_EFF = 1.0, 0.9, 0.0, 1000.0, 200.0


def reference_wob_n(theta_deg: float) -> float:
    f_cyl = axial.cylinder_force_n(P_A, P_B, AREA_A, AREA_B)
    f_feed = axial.feed_force_n(f_cyl, RATIO, EFFICIENCY, LOSS)
    return float(axial.wob_n(axial.bit_force_n(f_feed, M_EFF, theta_deg, DRAG)))


# ---------------------------------------------------------------------- functions


def test_cylinder_force_reference() -> None:
    assert axial.cylinder_force_n(P_A, P_B, AREA_A, AREA_B) == pytest.approx(18.2e3)


@pytest.mark.parametrize(
    "theta_deg, wob_kn", [(90.0, 15.38), (0.0, 17.34), (180.0, 13.42)]
)  # horizontal, down, up
def test_wob_reference_by_attitude(theta_deg: float, wob_kn: float) -> None:
    assert reference_wob_n(theta_deg) / 1e3 == pytest.approx(wob_kn, abs=0.005)


def test_down_and_up_differ_by_twice_the_string_weight() -> None:
    difference = reference_wob_n(0.0) - reference_wob_n(180.0)
    assert difference == pytest.approx(2.0 * M_EFF * units.G_M_S2)
    assert difference / 1e3 == pytest.approx(3.92, abs=0.005)
    assert reference_wob_n(60.0) - reference_wob_n(90.0) == pytest.approx(
        0.5 * M_EFF * units.G_M_S2
    )


def test_gravity_is_not_added_to_a_reading_that_includes_the_weight() -> None:
    f_feed = 16.38e3
    with_weight = [
        float(axial.bit_force_n(f_feed, M_EFF, theta, DRAG, includes_weight=True))
        for theta in (0.0, 90.0, 180.0)
    ]
    assert with_weight == pytest.approx([15.38e3] * 3)
    assert float(axial.bit_force_n(f_feed, M_EFF, 0.0, DRAG)) == pytest.approx(
        15.38e3 + M_EFF * units.G_M_S2
    )


def test_acceleration_and_contact() -> None:
    # A decelerating string presses harder on the bit; a negative balance is no contact.
    assert float(axial.bit_force_n(10e3, 200.0, 90.0, 0.0, accel_m_s2=-2.0)) == pytest.approx(
        10.4e3
    )
    assert float(axial.bit_force_n(1e3, 200.0, 180.0)) < 0.0
    assert axial.wob_n(np.array([-500.0, 0.0, 700.0])).tolist() == [0.0, 0.0, 700.0]


def test_inverse_functions_round_trip() -> None:
    wob = np.array([5.0e3, 15.38e3, 40.0e3])
    for theta, includes_weight in ((0.0, False), (135.0, False), (0.0, True)):
        f_feed = axial.feed_force_for_bit_n(wob, M_EFF, theta, DRAG, includes_weight)
        f_cyl = axial.cylinder_force_for_feed_n(f_feed, 0.5, EFFICIENCY, 300.0)
        p_a = axial.supply_pressure_pa(f_cyl, P_B, AREA_A, AREA_B)
        back = axial.bit_force_n(
            axial.feed_force_n(axial.cylinder_force_n(p_a, P_B, AREA_A, AREA_B), 0.5, 0.9, 300.0),
            M_EFF,
            theta,
            DRAG,
            includes_weight=includes_weight,
        )
        assert back == pytest.approx(wob)
    assert float(axial.supply_pressure_pa(-1.0e6, P_B, AREA_A, AREA_B)) == 0.0


def test_rod_joints_count_from_the_first_rod_and_the_pitch() -> None:
    md = np.array([0.0, 3.99, 4.0, 7.65, 7.66, 11.32, 15.0])
    assert axial.rod_joints(md, 4.0, 3.66).tolist() == [0, 0, 1, 1, 2, 3, 4]
    assert axial.rod_count(md, 4.0, 3.66).tolist() == [1, 1, 2, 2, 3, 4, 5]
    assert axial.rod_joints(md, None, 3.66).tolist() == [0, 1, 1, 2, 2, 3, 4]
    assert axial.rod_joints(md, 4.0, None).tolist() == [0] * 7  # single pass


def test_effective_mass_from_the_string() -> None:
    count = np.array([1, 2, 4])
    length = axial.string_length_m(count, 4.0, 3.66, md_m=np.array([1.0, 5.0, 12.0]))
    assert length.tolist() == pytest.approx([4.0, 7.66, 14.98])
    assert axial.effective_mass_kg(length, 7.5, 1.5, 0.0).tolist() == pytest.approx(
        [31.5, 58.95, 113.85]
    )
    # A single-pass string is as long as the hole is deep; a DTH hammer adds its mass.
    single = axial.string_length_m(1, None, None, md_m=np.array([2.0, 9.0]))
    assert axial.effective_mass_kg(single, 25.0, 25.0, 100.0).tolist() == pytest.approx(
        [175.0, 350.0]
    )


# ------------------------------------------------------------------------- engine


def attitude_raw(includes_weight: bool = False, **string: Any) -> dict[str, Any]:
    """Three holes from one point: down, horizontal and up, the same feed pressure.

    A rotary configuration with the Phase 1 model; the string is one 4 m rod of 200 kg
    with the bit (the mass of the reference condition) unless ``string`` says otherwise.
    """
    raw = kit_raw(interaction={"model": "simple_v0"})
    entry = raw["equipment"][0]
    del entry["profile"]
    entry["tool"] = {"bit_d_mm": 229}
    entry["limits"] = {"torque_max_nm": 50000}
    entry["control"] = {"feed_pressure_bar": 100, "rpm": 90}
    entry["string"] = {"rod_length_m": string.pop("rod_length_m", 4.0)}
    entry["assumed"] = {
        "feed": {
            "ratio": 1.0,
            "efficiency": 0.9,
            "loss_kn": 0.0,
            "return_pressure_bar": 15,
            "includes_weight": includes_weight,
        },
        "string": {"rod_mass_kg_per_m": 47.5, "bit_mass_kg": 10.0, "drag_kn": 1.0, **string},
    }
    raw["pattern"]["holes"] = [
        {"collar_m": [10.5, 10.5, 10.0], "theta_deg": theta, "az_deg": 90, "length_m": 3.0}
        for theta in (0, 90, 180)
    ]
    return raw


def by_hole(result: RunResult, table: str, column: str) -> dict[str, np.ndarray]:
    frame = result.log[table] if table in result.log else result.truth[table]
    return {hole: own[column].to_numpy() for hole, own in frame.groupby("hole_id")}


def test_engine_reflects_the_attitude_in_the_true_bit_force() -> None:
    result = run_scenario(Scenario.model_validate(attitude_raw()))
    wob = by_hole(result, "interval_truth", "wob_true_N")
    down, level, up = wob["H001"], wob["H002"], wob["H003"]
    # Rotary defaults: areas ten times the reference condition, so F_cyl = 182 kN.
    f_feed = 0.9 * (100e5 * 0.020 - 15e5 * 0.012)
    assert level == pytest.approx(f_feed - 1000.0)
    assert down - up == pytest.approx(2.0 * 200.0 * units.G_M_S2)
    assert down - level == pytest.approx(200.0 * units.G_M_S2)
    assert (down - up)[0] / 1e3 == pytest.approx(3.92, abs=0.005)
    # The measured supply pressure is the same in the three holes.
    pressure = by_hole(result, "interval", "p_feed_A")
    assert pressure["H001"] == pytest.approx(100e5)
    assert np.array_equal(pressure["H001"], pressure["H002"])
    assert np.array_equal(pressure["H001"], pressure["H003"])
    # The derived channel uses the planned attitude and the nominal dimensions.
    derived = by_hole(result, "interval", "wob_N")
    for hole_id in ("H001", "H002", "H003"):
        assert derived[hole_id] == pytest.approx(wob[hole_id])
    # A harder push drills faster with this model.
    rate = by_hole(result, "interval_truth", "rop_true_m_s")
    assert (rate["H001"] > rate["H002"]).all() and (rate["H002"] > rate["H003"]).all()


def test_engine_does_not_add_gravity_when_the_reading_includes_the_weight() -> None:
    result = run_scenario(Scenario.model_validate(attitude_raw(includes_weight=True)))
    wob = by_hole(result, "interval_truth", "wob_true_N")
    expected = 0.9 * (100e5 * 0.020 - 15e5 * 0.012) - 1000.0
    for hole_id in ("H001", "H002", "H003"):
        assert wob[hole_id] == pytest.approx(expected)
    derived = by_hole(result, "interval", "wob_N")
    assert derived["H001"] == pytest.approx(expected)
    document = result.rig_configs[0].nominal.feed
    assert document.includes_weight is True


def test_engine_adds_the_mass_of_each_rod() -> None:
    raw = attitude_raw(rod_length_m=1.0)
    result = run_scenario(Scenario.model_validate(raw))
    truth = result.interval_truth
    log = result.interval
    down = (truth["hole_id"] == "H001").to_numpy()
    # As floats: pandas before 2.2 gives a nullable integer column as objects.
    rods = log.loc[down, "rod_count"].to_numpy(dtype=float)
    assert sorted(set(rods)) == [1, 2, 3]
    wob = truth.loc[down, "wob_true_N"].to_numpy()
    mass = 10.0 + 47.5 * rods  # bit and rods of 1 m
    f_feed = 0.9 * (100e5 * 0.020 - 15e5 * 0.012)
    assert wob == pytest.approx(f_feed - 1000.0 + mass * units.G_M_S2)
    # Horizontal: the weight does not act along the hole.
    level = (truth["hole_id"] == "H002").to_numpy()
    assert np.ptp(truth.loc[level, "wob_true_N"].to_numpy()) == pytest.approx(0.0, abs=1e-6)
    # Up-hole: every rod takes force away from the bit.
    up = truth.loc[truth["hole_id"] == "H003", "wob_true_N"].to_numpy()
    assert (np.diff(up) <= 1e-6).all() and up[-1] < up[0]


def test_force_command_holds_the_reading_not_the_bit_force() -> None:
    """With a feed force command the controller holds the feed force; the string weight
    still adds to the bit force of a down hole."""
    raw = attitude_raw()
    raw["equipment"][0]["control"] = {"feed_force_kn": 150, "rpm": 90}
    result = run_scenario(Scenario.model_validate(raw))
    wob = by_hole(result, "interval_truth", "wob_true_N")
    assert wob["H002"] == pytest.approx(150e3 - 1000.0)
    assert wob["H001"] - wob["H003"] == pytest.approx(2.0 * 200.0 * units.G_M_S2)
    pressure = by_hole(result, "interval", "p_feed_A")
    assert np.array_equal(pressure["H001"], pressure["H003"])
