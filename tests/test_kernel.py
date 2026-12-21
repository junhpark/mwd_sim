"""Float functions of the time loop against the array models (eqs. M1 to M3, W2 to W5)
and the contact solver of eq. A6."""

from __future__ import annotations

import numpy as np
import pytest

from mwd_sim.engine.step import solve_force
from mwd_sim.interaction import kernel
from mwd_sim.interaction import percussive_kit_v1 as percussive
from mwd_sim.interaction import rotary_kit_v1 as rotary
from mwd_sim.interaction.energy import area_m2
from mwd_sim.mechanics import axial, impact

N = 1000
REL = 1e-12


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(7)


def close(value: float, expected: float) -> bool:
    return value == pytest.approx(float(expected), rel=REL, abs=1e-300)


def test_rotary_floats_match_the_array_model(rng: np.random.Generator) -> None:
    for _ in range(N):
        wob, f0, f_ref = rng.uniform(0, 4e5), rng.uniform(0, 5e4), rng.uniform(1e4, 3e5)
        d0, a, b = rng.uniform(0.005, 0.04), rng.choice([1.0, 0.8, 1.3]), rng.uniform(0, 1)
        eta, omega = rng.uniform(0.3, 1.0), rng.uniform(0, 15)
        d, k_cut, mu = rng.uniform(0.1, 0.35), rng.uniform(2e7, 3e8), rng.uniform(0, 0.1)
        x = kernel.load_ratio(wob, f0, f_ref)
        assert close(x, rotary.load_ratio(wob, f0, f_ref))
        d_rev = kernel.penetration_per_rev_m(x, d0, a, b, eta)
        expected_d_rev = rotary.penetration_per_rev_m(x, d0, a, b, 1.0, eta)
        assert close(d_rev, expected_d_rev)
        rate = kernel.rotary_rate_m_s(omega, d_rev)
        expected_rate = rotary.penetration_rate_m_s(omega, expected_d_rev)
        assert close(rate, expected_rate)
        torque = kernel.rotary_torque_nm(wob, d, k_cut, area_m2(d), d_rev, mu)
        assert close(torque, rotary.required_torque_nm(wob, d, k_cut, expected_d_rev, mu))
        fracture = rng.uniform(1.0, 1.5)
        folded = kernel.rate_m_s(
            kernel.ROTARY, wob, f0, f_ref, a, b, omega / kernel.TWO_PI * d0 * eta * fracture
        )
        assert close(folded, expected_rate * fracture)


def test_percussive_floats_match_the_array_model(rng: np.random.Generator) -> None:
    for _ in range(N):
        d = rng.uniform(0.04, 0.2)
        omega, freq = rng.uniform(0, 25), rng.uniform(0, 100)
        s_opt, sigma = 0.10 * d, 0.07 * d
        wob = rng.uniform(0, 3e4)
        eta_max, f_c = rng.uniform(0.5, 1.0), rng.choice([0.0, 4e3, 8e3])
        e_blow, eta_tr = rng.uniform(50, 800), rng.uniform(0.5, 1.0)
        e_th, s_break = rng.uniform(0, 200), rng.uniform(5e7, 6e8)
        eta, mu = rng.uniform(0.3, 1.0), rng.uniform(0, 1)
        g = kernel.index_factor(d, omega, freq, s_opt, sigma)
        expected_g = float(
            np.where(
                omega > 0,
                percussive.index_factor(impact.gauge_travel_m(d, omega, freq), s_opt, sigma),
                0.0,
            )
        )
        assert close(g, expected_g)
        eta_c = kernel.contact_efficiency(wob, eta_max, f_c)
        assert close(eta_c, impact.contact_efficiency(wob, eta_max, f_c))
        e_abs = e_blow * eta_tr * eta_c
        volume = kernel.blow_volume_m3(e_abs, e_th, s_break, g, eta)
        expected_volume = percussive.blow_volume_m3(e_abs, e_th, s_break, expected_g, 1.0, eta)
        assert close(volume, expected_volume)
        rate = kernel.percussive_rate_m_s(freq, volume, area_m2(d))
        expected_rate = percussive.penetration_rate_m_s(freq, expected_volume, d)
        assert close(rate, expected_rate)
        assert close(kernel.percussive_torque_nm(wob, d, mu), percussive.bit_torque_nm(wob, d, mu))
        folded = kernel.rate_m_s(
            kernel.PERCUSSIVE,
            wob,
            eta_max,
            f_c,
            e_blow * eta_tr,
            e_th,
            freq * g * eta / (s_break * area_m2(d)),
        )
        assert folded == pytest.approx(float(expected_rate), rel=1e-10, abs=1e-300)


def test_impact_floats_match_the_array_functions(rng: np.random.Generator) -> None:
    for _ in range(N):
        p, e, f, p_rated = rng.uniform(0, 3e7), 300.0, 60.0, rng.uniform(1e7, 3e7)
        assert close(impact.blow_energy_float_j(p, e, p_rated), impact.blow_energy_j(p, e, p_rated))
        assert close(impact.blow_freq_float_hz(p, f, p_rated), impact.blow_freq_hz(p, f, p_rated))
        length, joints = rng.uniform(0, 40), int(rng.integers(0, 8))
        alpha, eta_joint = rng.uniform(0, 0.05), rng.uniform(0.8, 1.0)
        assert close(
            impact.rod_transfer_float(length, joints, alpha, eta_joint),
            impact.rod_transfer(length, joints, alpha, eta_joint),
        )


def test_a6_reference_value() -> None:
    """docs/PHYSICS.md §13: K = 150 kN·s/m and the steady state is a root of eq. A6."""
    k, m, dt = 1.0e7, 250.0, 0.005
    c = axial.contact_damping_n_s_per_m(k, 1.0, m)
    assert c == pytest.approx(1.0e5)
    assert axial.step_stiffness_n_s_per_m(k, c, dt) == pytest.approx(150.0e3)

    def rate(force: float) -> float:
        return 1.0e-6 * force

    f_drive = 10.08e3
    force = axial.contact_force_n(rate, k, c, m, dt, f_drive / k, rate(f_drive), f_drive)
    assert force == pytest.approx(10.08e3, rel=1e-12)
    # Away from the steady state the force changes; without overlap there is none.
    assert axial.contact_force_n(rate, k, c, m, dt, 0.5 * f_drive / k, 0.0, f_drive) < f_drive
    assert axial.contact_force_n(rate, k, c, m, dt, 0.0, 0.01, f_drive) == 0.0
    # At the speed limit the cylinder holds less than the commanded force.
    v_cap = 0.5 * rate(f_drive)
    capped = axial.contact_force_at_speed_n(rate, k, c, dt, f_drive / k, v_cap)
    held = axial.drive_force_at_speed_n(capped, m, v_cap, v_cap, dt)
    assert held == pytest.approx(capped)
    assert capped + axial.step_stiffness_n_s_per_m(k, c, dt) * rate(capped) == pytest.approx(
        f_drive + 150.0e3 * v_cap
    )
    p_a = axial.supply_pressure_for_drive_pa(
        18.2e3 * 0.9, 0.0, 9.80665, 0.0, 0.9, 0.0, 15e5, 20e-4, 12e-4
    )
    assert p_a == pytest.approx(100e5)


def test_fast_solver_finds_the_bisection_root(rng: np.random.Generator) -> None:
    for _ in range(N):
        kind = int(rng.integers(0, 2))
        if kind == kernel.ROTARY:
            args = (rng.uniform(0, 5e4), rng.uniform(1e4, 3e5), rng.choice([1.0, 0.8, 1.3]),
                    rng.uniform(0, 1), rng.uniform(0, 0.05))  # fmt: skip
        else:
            args = (rng.uniform(0.5, 1.0), rng.choice([0.0, 4e3, 8e3]), rng.uniform(50, 800),
                    rng.uniform(0, 200), rng.uniform(0, 2e-4))  # fmt: skip
        lhs, k_rate = rng.uniform(1.0, 5.0), rng.uniform(1e4, 5e5)
        rhs = rng.uniform(-1e3, 3e5)
        guess = rng.uniform(0, 3e5)

        def rate(force: float, kind: int = kind, args: tuple = args) -> float:
            return kernel.rate_m_s(kind, force, *args)

        expected = axial.bisect_force_n(rate, lhs, k_rate, rhs)
        force = solve_force(kind, *args, lhs, k_rate, rhs, guess)
        assert force == pytest.approx(expected, rel=1e-9, abs=1e-6)
        if force > 0:
            assert lhs * force + k_rate * rate(force) == pytest.approx(rhs, rel=1e-9)
