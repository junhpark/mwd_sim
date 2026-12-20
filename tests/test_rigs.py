from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from mwd_sim.config import PercussiveRigConfig, RotaryRigConfig
from mwd_sim.geology.grid import RockSamples
from mwd_sim.rigs import PR_KEY, PercussiveRig, Rig, RotaryRig, make_rig


def rock(ucs_mpa: Any, depth_m: Any = 0.0, fracture_index: Any = 0.0) -> RockSamples:
    ucs = np.atleast_1d(np.asarray(ucs_mpa, dtype=float)) * 1e6
    return RockSamples(
        depth_m=np.broadcast_to(np.asarray(depth_m, dtype=float), ucs.shape),
        unit_id=np.zeros(ucs.shape, dtype=int),
        ucs_pa=ucs,
        abrasivity=np.full(ucs.shape, 0.4),
        fracture_index=np.broadcast_to(np.asarray(fracture_index, dtype=float), ucs.shape),
        is_void=np.zeros(ucs.shape, dtype=bool),
    )


def rotary_rig(**overrides: Any) -> RotaryRig:
    data: dict[str, Any] = {
        "id": "R1",
        "kind": "rotary",
        "bit_diameter_mm": 251,
        "setpoints": {"feed_force_kn": 250, "rpm": 90},
    }
    data.update(overrides)
    return RotaryRig(RotaryRigConfig.model_validate(data))


def percussive_rig(**overrides: Any) -> PercussiveRig:
    data: dict[str, Any] = {
        "id": "J1",
        "kind": "percussive",
        "hammer": "top",
        "bit_diameter_mm": 45,
        "setpoints": {"percussion_pressure_bar": 200, "feed_pressure_bar": 80},
    }
    data.update(overrides)
    return PercussiveRig(PercussiveRigConfig.model_validate(data))


def rotary_controls(feed_force_kn: Any = 250.0, rpm: Any = 90.0) -> dict[str, np.ndarray]:
    return {
        "feed_force_n": np.asarray(feed_force_kn, dtype=float) * 1e3,
        "rot_speed_rad_s": np.asarray(rpm, dtype=float) * 2.0 * np.pi / 60.0,
    }


def percussive_controls(percussion_bar: Any = 200.0, feed_bar: Any = 80.0) -> dict[str, np.ndarray]:
    return {
        "percussion_pressure_pa": np.asarray(percussion_bar, dtype=float) * 1e5,
        "feed_pressure_pa": np.asarray(feed_bar, dtype=float) * 1e5,
    }


def pr_m_per_min(response: dict[str, np.ndarray]) -> np.ndarray:
    return response[PR_KEY] * 60.0


# ----------------------------------------------------------------------------- rotary

# docs/v0/PHYSICS.md §3.5
ROTARY_REFERENCE = [
    (30, 0.374, 10581),
    (60, 0.301, 9750),
    (120, 0.228, 8809),
    (200, 0.174, 8014),
    (250, 0.150, 7628),
]


@pytest.mark.parametrize(("ucs_mpa", "pr_ref", "torque_ref"), ROTARY_REFERENCE)
def test_rotary_reference_values(ucs_mpa: float, pr_ref: float, torque_ref: float) -> None:
    rig = rotary_rig()
    response = rig.response(rock(ucs_mpa), rig.setpoints)
    assert pr_m_per_min(response)[0] == pytest.approx(pr_ref, rel=0.01)
    assert response["torque_nm"][0] == pytest.approx(torque_ref, rel=0.01)


def test_rotary_reference_specific_energy() -> None:
    rig = rotary_rig()
    samples = rock(120)
    se_pa = rig.specific_energy_pa(samples, rig.response(samples, rig.setpoints))
    assert se_pa[0] / 1e6 == pytest.approx(447, rel=0.01)


def test_rotary_air_pressure_follows_r4() -> None:
    rig = rotary_rig()
    response = rig.response(rock(120), rig.setpoints)
    expected_bar = 3.0 + 0.5 * pr_m_per_min(response)
    assert response["air_pressure_pa"] / 1e5 == pytest.approx(expected_bar)


def test_rotary_values_stay_in_plausible_range() -> None:
    """docs/v0/PHYSICS.md §7."""
    rig = rotary_rig()
    response = rig.response(rock(np.linspace(30, 250, 50)), rig.setpoints)
    pr = pr_m_per_min(response)
    assert np.all((pr > 0.1) & (pr < 0.5))
    assert np.all((response["torque_nm"] > 5000) & (response["torque_nm"] < 15000))
    assert all(np.all(np.isfinite(v) & (v >= 0)) for v in response.values())


def test_rotary_pr_decreases_and_torque_increases_as_rock_weakens() -> None:
    rig = rotary_rig()
    response = rig.response(rock(np.linspace(20, 300, 100)), rig.setpoints)
    assert np.all(np.diff(response[PR_KEY]) < 0)
    assert np.all(np.diff(response["torque_nm"]) < 0)


def test_rotary_pr_rises_with_feed_force_and_rpm() -> None:
    rig = rotary_rig()
    samples = rock(np.full(20, 120.0))
    by_force = rig.response(samples, rotary_controls(feed_force_kn=np.linspace(100, 350, 20)))
    by_rpm = rig.response(samples, rotary_controls(rpm=np.linspace(50, 130, 20)))
    assert np.all(np.diff(by_force[PR_KEY]) > 0)
    assert np.all(np.diff(by_rpm[PR_KEY]) > 0)


def test_rotary_pr_scale_and_strength_floor() -> None:
    samples = rock([120.0, 5000.0])
    base = rotary_rig().response(samples, rotary_controls())
    scaled = rotary_rig(pr_scale=0.9).response(samples, rotary_controls())
    assert scaled[PR_KEY] == pytest.approx(0.9 * base[PR_KEY])
    # Beyond ~960 MPa the strength term is held at its floor of 1.0.
    floor_ft_per_h = 1.0 * (250 / 4.448222) / (251 / 25.4) * 90 / 300
    assert pr_m_per_min(base)[1] == pytest.approx(floor_ft_per_h * 0.3048 / 60)


def test_rotary_torque_limit_reduces_feed_force() -> None:
    rig = rotary_rig(limits={"torque_max_nm": 9000})
    samples = rock([30.0, 60.0, 120.0, 250.0])
    controls = rig.limit_controls(samples, rotary_controls())
    response = rig.response(samples, controls)
    assert response["torque_nm"][:2] == pytest.approx(9000, rel=1e-6)
    assert np.all(response["torque_nm"] <= 9000 * (1 + 1e-9))
    assert np.all(controls["feed_force_n"][:2] < 250e3)
    assert controls["feed_force_n"][2:] == pytest.approx(250e3)
    unlimited = rotary_rig()
    assert unlimited.limit_controls(samples, rotary_controls())["feed_force_n"].max() == 250e3


def test_response_is_pure() -> None:
    rig = rotary_rig()
    samples, controls = rock(np.linspace(30, 250, 10)), rotary_controls()
    first = rig.response(samples, controls)
    second = rig.response(samples, controls)
    assert all(np.array_equal(first[k], second[k]) for k in first)
    assert controls["feed_force_n"] == 250e3


# ------------------------------------------------------------------------- percussive

# docs/v0/PHYSICS.md §4.6
PERCUSSIVE_REFERENCE = [(80, 3.714), (150, 1.981), (220, 1.350)]


@pytest.mark.parametrize(("ucs_mpa", "pr_ref"), PERCUSSIVE_REFERENCE)
def test_percussive_reference_values(ucs_mpa: float, pr_ref: float) -> None:
    rig = percussive_rig()
    response = rig.response(rock(ucs_mpa), rig.setpoints)
    assert pr_m_per_min(response)[0] == pytest.approx(pr_ref, rel=0.01)


def test_percussive_soft_rock_exceeds_feed_speed_limit() -> None:
    rig = percussive_rig()
    response = rig.response(rock(40), rig.setpoints)
    assert pr_m_per_min(response)[0] == pytest.approx(7.4, rel=0.01)
    assert response[PR_KEY][0] > rig.max_feed_speed_m_per_s


def test_percussive_values_stay_in_plausible_range() -> None:
    """docs/v0/PHYSICS.md §7."""
    rig = percussive_rig()
    response = rig.response(rock(np.linspace(80, 250, 50)), rig.setpoints)
    pr = pr_m_per_min(response)
    assert np.all((pr > 1.0) & (pr < 4.0))
    assert all(np.all(np.isfinite(v) & (v >= 0)) for v in response.values())


def test_percussive_pr_decreases_with_strength() -> None:
    rig = percussive_rig()
    response = rig.response(rock(np.linspace(40, 300, 100)), rig.setpoints)
    assert np.all(np.diff(response[PR_KEY]) < 0)


def test_percussive_pr_rises_with_percussion_pressure() -> None:
    rig = percussive_rig()
    pressure = np.linspace(120, 240, 20)
    # Keep the feed matched (r = 1) so that only the percussion power changes.
    response = rig.response(rock(np.full(20, 150.0)), percussive_controls(pressure, 0.4 * pressure))
    assert np.all(np.diff(response[PR_KEY]) > 0)


def test_percussive_pr_drops_when_feed_is_off_optimum() -> None:
    rig = percussive_rig()
    feed = np.array([40.0, 60.0, 80.0, 110.0, 150.0])
    pr = rig.response(rock(np.full(5, 150.0)), percussive_controls(200.0, feed))[PR_KEY]
    assert np.argmax(pr) == 2
    assert np.all(np.diff(pr[:3]) > 0)
    assert np.all(np.diff(pr[2:]) < 0)


def test_top_hammer_loses_pr_at_each_rod_joint_and_dth_does_not() -> None:
    depth = np.array([1.0, 3.0, 4.0, 7.0, 7.5, 11.5])
    samples = rock(np.full(6, 150.0), depth_m=depth)
    top = percussive_rig(rod_length_m=3.66)
    dth = percussive_rig(hammer="dth", rod_length_m=3.66)
    pr_top = top.response(samples, top.setpoints)[PR_KEY]
    pr_dth = dth.response(samples, dth.setpoints)[PR_KEY]
    assert pr_top[1] == pytest.approx(pr_top[0])
    assert pr_top[2] == pytest.approx(pr_top[0] * 0.96)
    assert pr_top[4] == pytest.approx(pr_top[0] * 0.96**2)
    assert pr_top[5] == pytest.approx(pr_top[0] * 0.96**3)
    assert np.allclose(pr_dth, pr_dth[0])
    assert top.rod_length_m == 3.66
    assert dth.rod_length_m is None


def test_percussive_rotation_and_damping_pressures() -> None:
    rig = percussive_rig()
    intact = rig.response(rock(150), rig.setpoints)
    fractured = rig.response(rock(150, fracture_index=0.8), rig.setpoints)
    pr_rel = pr_m_per_min(intact)[0] / 2.0
    assert intact["rotation_pressure_pa"][0] / 1e5 == pytest.approx(30 + 0.25 * 80 + 8 * pr_rel)
    assert intact["damping_pressure_pa"][0] / 1e5 == pytest.approx(20 + 0.5 * 80 - 6 * pr_rel)
    delta_bar = (fractured["rotation_pressure_pa"][0] - intact["rotation_pressure_pa"][0]) / 1e5
    assert delta_bar == pytest.approx(25 * 0.8)
    very_soft = rig.response(rock(2), rig.setpoints)
    assert very_soft["damping_pressure_pa"][0] == 0.0


def test_percussive_specific_energy_equals_k_se_times_ucs() -> None:
    rig = percussive_rig()
    samples = rock([80.0, 150.0], depth_m=[0.0, 5.0])
    se_pa = rig.specific_energy_pa(samples, rig.response(samples, rig.setpoints))
    assert se_pa == pytest.approx(1.6 * samples.ucs_pa)


# ---------------------------------------------------------------------------- common


def test_rigs_satisfy_the_common_interface() -> None:
    rigs: list[Rig] = [
        make_rig(RotaryRigConfig.model_validate(
            {"id": "R1", "kind": "rotary", "bit_diameter_mm": 251,
             "setpoints": {"feed_force_kn": 250, "rpm": 90}}
        )),
        make_rig(PercussiveRigConfig.model_validate(
            {"id": "J1", "kind": "percussive", "bit_diameter_mm": 45,
             "setpoints": {"percussion_pressure_bar": 200, "feed_pressure_bar": 80}}
        )),
    ]  # fmt: skip
    assert [rig.kind for rig in rigs] == ["rotary", "percussive"]
    for rig in rigs:
        response = rig.response(rock([100.0, 150.0]), rig.setpoints)
        assert set(response) == {channel.key for channel in rig.channels}
        assert tuple(channel.column for channel in rig.channels) == rig.channel_names
        assert set(rig.control_names) <= set(response)
        assert set(rig.setpoints) == set(rig.control_names)
        assert all(v.shape == (2,) for v in response.values())
