"""The Phase 1 drilling models (eqs. R1 to R4, P1 to P5) behind the model interface.

Ported from the Phase 1 tests of ``rigs/``: the reference values of
docs/v0/PHYSICS.md §3.5 and §4.6 must not change.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from mwd_sim import units
from mwd_sim.config import Scenario, SimpleV0Percussive, SimpleV0Rotary
from mwd_sim.engine.quasi_static import ConfigState, solve_steps
from mwd_sim.geology.grid import RockSamples
from mwd_sim.interaction import BitLoad, InteractionModel, ToolState, make_model
from mwd_sim.interaction import simple_v0 as v0
from mwd_sim.interaction.simple_v0 import SimpleV0PercussiveModel, SimpleV0RotaryModel

from .conftest import PERCUSSIVE_RIG, uniform_raw

ROTARY_D_M = 0.251
PERCUSSIVE_D_M = 0.045


def rock(ucs_mpa: Any, md_m: Any = 0.0, fracture_index: Any = 0.0) -> RockSamples:
    ucs = np.atleast_1d(np.asarray(ucs_mpa, dtype=float)) * 1e6
    return RockSamples(
        md_m=np.broadcast_to(np.asarray(md_m, dtype=float), ucs.shape),
        unit_id=np.zeros(ucs.shape, dtype=int),
        ucs_pa=ucs,
        abrasivity=np.full(ucs.shape, 0.4),
        fracture_index=np.broadcast_to(np.asarray(fracture_index, dtype=float), ucs.shape),
        is_void=np.zeros(ucs.shape, dtype=bool),
    )


def rotary_load(feed_force_kn: Any = 250.0, rpm: Any = 90.0) -> BitLoad:
    return BitLoad(
        wob_n=np.asarray(feed_force_kn, dtype=float) * 1e3,
        rot_speed_rad_s=units.rpm_to_rad_s(rpm),
    )


def percussive_load(
    c: SimpleV0Percussive,
    percussion_bar: Any = 200.0,
    feed_bar: Any = 80.0,
    n_joint: Any = 0,
) -> BitLoad:
    """Delivered energy per blow and blow frequency (eqs. P1, P2), as the engine builds them."""
    p_perc = np.asarray(percussion_bar, dtype=float) * 1e5
    p_feed = np.asarray(feed_bar, dtype=float) * 1e5
    energy = (
        v0.blow_energy_j(p_perc, c)
        * v0.joint_transfer(n_joint, c)
        * v0.feed_match(p_feed, p_perc, c)
    )
    return BitLoad(
        wob_n=np.nan,
        rot_speed_rad_s=0.0,
        impact_energy_j=energy,
        impact_freq_hz=v0.blow_freq_hz(p_perc, c),
    )


def pr_m_per_min(rop_m_s: Any) -> np.ndarray:
    return np.asarray(rop_m_s) * 60.0


ROTARY = SimpleV0RotaryModel()
PERCUSSIVE = SimpleV0PercussiveModel()
ROTARY_TOOL = ToolState(bit_d_m=ROTARY_D_M)
PERCUSSIVE_TOOL = ToolState(bit_d_m=PERCUSSIVE_D_M)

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
    response = ROTARY.respond(rock(ucs_mpa), rotary_load(), ROTARY_TOOL)
    assert pr_m_per_min(response.rop_m_s)[0] == pytest.approx(pr_ref, rel=0.01)
    assert response.torque_req_nm[0] == pytest.approx(torque_ref, rel=0.01)


def test_rotary_reference_specific_energy() -> None:
    """Eq. R3 (Teale) at 120 MPa: 447 MPa."""
    response = ROTARY.respond(rock(120), rotary_load(), ROTARY_TOOL)
    area = np.pi * ROTARY_D_M**2 / 4
    se_pa = 250e3 / area + units.rpm_to_rad_s(90) * response.torque_req_nm / (
        area * response.rop_m_s
    )
    assert se_pa[0] / 1e6 == pytest.approx(447, rel=0.01)


def test_rotary_air_pressure_follows_r4() -> None:
    samples, load = rock(120), rotary_load()
    response = ROTARY.respond(samples, load, ROTARY_TOOL)
    aux = ROTARY.aux_channels(samples, load, ROTARY_TOOL, {})
    expected_bar = 3.0 + 0.5 * pr_m_per_min(response.rop_m_s)
    assert units.abs_to_gauge(aux["air_p"]) / 1e5 == pytest.approx(expected_bar)


def test_rotary_values_stay_in_plausible_range() -> None:
    """docs/v0/PHYSICS.md §7."""
    response = ROTARY.respond(rock(np.linspace(30, 250, 50)), rotary_load(), ROTARY_TOOL)
    pr = pr_m_per_min(response.rop_m_s)
    assert np.all((pr > 0.1) & (pr < 0.5))
    assert np.all((response.torque_req_nm > 5000) & (response.torque_req_nm < 15000))


def test_rotary_pr_decreases_and_torque_increases_as_rock_weakens() -> None:
    response = ROTARY.respond(rock(np.linspace(20, 300, 100)), rotary_load(), ROTARY_TOOL)
    assert np.all(np.diff(response.rop_m_s) < 0)
    assert np.all(np.diff(response.torque_req_nm) < 0)


def test_rotary_pr_rises_with_feed_force_and_rpm() -> None:
    samples = rock(np.full(20, 120.0))
    by_force = ROTARY.respond(
        samples, rotary_load(feed_force_kn=np.linspace(100, 350, 20)), ROTARY_TOOL
    )
    by_rpm = ROTARY.respond(samples, rotary_load(rpm=np.linspace(50, 130, 20)), ROTARY_TOOL)
    assert np.all(np.diff(by_force.rop_m_s) > 0)
    assert np.all(np.diff(by_rpm.rop_m_s) > 0)


def test_rotary_pr_scale_and_strength_floor() -> None:
    samples = rock([120.0, 5000.0])
    base = ROTARY.respond(samples, rotary_load(), ROTARY_TOOL)
    scaled = SimpleV0RotaryModel(SimpleV0Rotary(pr_scale=0.9)).respond(
        samples, rotary_load(), ROTARY_TOOL
    )
    assert scaled.rop_m_s == pytest.approx(0.9 * base.rop_m_s)
    # Beyond ~960 MPa the strength term is held at its floor of 1.0.
    floor_ft_per_h = 1.0 * (250 / 4.448222) / (251 / 25.4) * 90 / 300
    assert pr_m_per_min(base.rop_m_s)[1] == pytest.approx(floor_ft_per_h * 0.3048 / 60)


def test_wear_scales_the_rate_but_not_the_torque() -> None:
    samples = rock([60.0, 120.0])
    new = ROTARY.respond(samples, rotary_load(), ROTARY_TOOL)
    worn = ROTARY.respond(samples, rotary_load(), ToolState(ROTARY_D_M, eta_wear=0.8))
    assert worn.rop_m_s == pytest.approx(0.8 * new.rop_m_s)
    assert np.array_equal(worn.torque_req_nm, new.torque_req_nm)


def test_torque_limit_reduces_the_bit_force() -> None:
    raw = uniform_raw(effects={"limits": {"enabled": True}})
    raw["rigs"][0]["limits"] = {"torque_max_nm": 9000}
    limited = Scenario.model_validate(raw)
    free = Scenario.model_validate(uniform_raw(effects={"limits": {"enabled": True}}))
    samples = rock([30.0, 60.0, 120.0, 250.0], md_m=[0.01, 0.03, 0.05, 0.07])
    out = {}
    for name, cfg in (("limited", limited), ("free", free)):
        rig = cfg.rig_configs()[0]
        commands = {
            "feed_force_n": np.full(4, 250e3),
            "rot_speed_rad_s": np.full(4, float(units.rpm_to_rad_s(90))),
        }
        hole = type("H", (), {"theta_deg": 0.0})()
        out[name] = solve_steps(
            hole, samples, rig, make_model(rig, cfg), cfg, commands, ConfigState("R1")
        )
    steps = out["limited"]
    assert steps.torque_nm[:2] == pytest.approx(9000, rel=1e-6)
    assert np.all(steps.torque_nm <= 9000 * (1 + 1e-9))
    assert np.all(steps.wob_n[:2] < 250e3)
    assert steps.wob_n[2:] == pytest.approx(250e3)
    assert steps.limit_active.tolist() == [True, True, False, False]
    # The feed pressure channel follows the lowered force.
    assert np.all(steps.channels["p_feed_A"][:2] < steps.channels["p_feed_A"][2:].min())
    assert out["free"].wob_n == pytest.approx(250e3)
    assert not out["free"].limit_active.any()


def test_response_is_pure() -> None:
    samples, load = rock(np.linspace(30, 250, 10)), rotary_load()
    first = ROTARY.respond(samples, load, ROTARY_TOOL)
    second = ROTARY.respond(samples, load, ROTARY_TOOL)
    assert np.array_equal(first.rop_m_s, second.rop_m_s)
    assert np.array_equal(first.torque_req_nm, second.torque_req_nm)
    assert load.wob_n == 250e3


# ------------------------------------------------------------------------- percussive

# docs/v0/PHYSICS.md §4.6
PERCUSSIVE_REFERENCE = [(80, 3.714), (150, 1.981), (220, 1.350)]
C = SimpleV0Percussive()


def percussive_pr(samples: RockSamples, **load: Any) -> np.ndarray:
    return np.asarray(
        PERCUSSIVE.respond(samples, percussive_load(C, **load), PERCUSSIVE_TOOL).rop_m_s
    )


@pytest.mark.parametrize(("ucs_mpa", "pr_ref"), PERCUSSIVE_REFERENCE)
def test_percussive_reference_values(ucs_mpa: float, pr_ref: float) -> None:
    assert pr_m_per_min(percussive_pr(rock(ucs_mpa)))[0] == pytest.approx(pr_ref, rel=0.01)


def test_percussive_soft_rock_exceeds_feed_speed_limit() -> None:
    pr = percussive_pr(rock(40))
    assert pr_m_per_min(pr)[0] == pytest.approx(7.4, rel=0.01)
    cfg = Scenario.model_validate(uniform_raw(rigs=[PERCUSSIVE_RIG]))
    assert pr[0] > cfg.rig_configs()[0].limits.feed_speed_max_m_s


def test_percussive_values_stay_in_plausible_range() -> None:
    """docs/v0/PHYSICS.md §7."""
    pr = pr_m_per_min(percussive_pr(rock(np.linspace(80, 250, 50))))
    assert np.all((pr > 1.0) & (pr < 4.0))


def test_percussive_pr_decreases_with_strength() -> None:
    assert np.all(np.diff(percussive_pr(rock(np.linspace(40, 300, 100)))) < 0)


def test_percussive_pr_rises_with_percussion_pressure() -> None:
    pressure = np.linspace(120, 240, 20)
    # Keep the feed matched (r = 1) so that only the percussion power changes.
    pr = percussive_pr(rock(np.full(20, 150.0)), percussion_bar=pressure, feed_bar=0.4 * pressure)
    assert np.all(np.diff(pr) > 0)


def test_percussive_pr_drops_when_feed_is_off_optimum() -> None:
    feed = np.array([40.0, 60.0, 80.0, 110.0, 150.0])
    pr = percussive_pr(rock(np.full(5, 150.0)), feed_bar=feed)
    assert np.argmax(pr) == 2
    assert np.all(np.diff(pr[:3]) > 0)
    assert np.all(np.diff(pr[2:]) < 0)


def test_each_rod_joint_costs_a_share_of_the_delivered_energy() -> None:
    pr = percussive_pr(rock(np.full(4, 150.0)), n_joint=np.array([0, 1, 2, 3]))
    assert pr[1:] / pr[0] == pytest.approx([0.96, 0.96**2, 0.96**3])


def test_percussive_rotation_and_damping_pressures() -> None:
    commands = {"feed_pressure_pa": np.array([80e5])}

    def aux(samples: RockSamples) -> dict[str, np.ndarray]:
        return PERCUSSIVE.aux_channels(samples, percussive_load(C), PERCUSSIVE_TOOL, commands)

    intact, fractured = aux(rock(150)), aux(rock(150, fracture_index=0.8))
    pr_rel = pr_m_per_min(percussive_pr(rock(150)))[0] / 2.0
    assert intact["p_rot_in"][0] / 1e5 == pytest.approx(30 + 0.25 * 80 + 8 * pr_rel)
    assert intact["p_damp"][0] / 1e5 == pytest.approx(20 + 0.5 * 80 - 6 * pr_rel)
    delta_bar = (fractured["p_rot_in"][0] - intact["p_rot_in"][0]) / 1e5
    assert delta_bar == pytest.approx(25 * 0.8)
    assert aux(rock(2))["p_damp"][0] == 0.0


def test_percussive_specific_energy_equals_k_se_times_ucs() -> None:
    samples = rock([80.0, 150.0])
    load = percussive_load(C, n_joint=np.array([0, 1]))
    rop = PERCUSSIVE.respond(samples, load, PERCUSSIVE_TOOL).rop_m_s
    area = np.pi * PERCUSSIVE_D_M**2 / 4
    se_pa = load.impact_energy_j * load.impact_freq_hz / (area * rop)
    assert se_pa == pytest.approx(1.6 * samples.ucs_pa)


# ---------------------------------------------------------------------------- common


def test_models_satisfy_the_common_interface() -> None:
    models: list[InteractionModel] = [ROTARY, PERCUSSIVE]
    assert [m.name for m in models] == ["simple_v0", "simple_v0"]
    assert [m.method for m in models] == ["rotary", "top_hammer"]
    loads = [rotary_load(), percussive_load(C)]
    tools = [ROTARY_TOOL, PERCUSSIVE_TOOL]
    for model, load, tool in zip(models, loads, tools, strict=True):
        response = model.respond(rock([100.0, 150.0]), load, tool)
        assert np.shape(response.rop_m_s) == (2,)
        assert np.shape(response.torque_req_nm) == (2,)
        assert response.params == {}
    assert np.isnan(PERCUSSIVE.respond(rock(100.0), loads[1], tools[1]).torque_req_nm).all()


def test_make_model_follows_method_and_coefficients() -> None:
    raw = uniform_raw(rigs=[{**PERCUSSIVE_RIG, "hammer": "dth", "k_se": 2.0}])
    cfg = Scenario.model_validate(raw)
    model = make_model(cfg.rig_configs()[0], cfg)
    assert (model.name, model.method) == ("simple_v0", "dth")
    assert model.coefficients.k_se == 2.0  # type: ignore[attr-defined]
