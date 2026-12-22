"""Rotation drive (docs/PHYSICS.md §3, eqs. H1, H2, H5, H6, H7)."""

from __future__ import annotations

from math import exp, inf, pi

import numpy as np
import pytest

from mwd_sim import units
from mwd_sim.engine import step as st
from mwd_sim.mechanics import rotation

RPM = 2.0 * pi / 60.0


def test_available_torque_reference_value() -> None:
    """§13 H5: 112 kW at 160 rpm is 6.68 kN·m."""
    assert rotation.torque_avail_nm(160 * RPM, inf, 112e3) == pytest.approx(6684.5, abs=0.5)
    assert rotation.torque_avail_nm(160 * RPM, 5000.0, 112e3) == 5000.0
    # At standstill only the torque bound is left: P_max / ω has no bound there.
    assert rotation.torque_avail_nm(0.0, 9000.0, 112e3) == 9000.0
    assert rotation.torque_avail_nm(10.0, 9000.0) == 9000.0


def test_droop_reference_value() -> None:
    """§13 H7: 12 kN·m reference, η_v 0.95, 90 rpm, load 6 kN·m: 2.25 rpm down."""
    gain = rotation.droop_gain_nm_s(12e3, 0.95, 90 * RPM)
    steady = rotation.steady_speed_rad_s(90 * RPM, 6e3, gain)
    assert (90 * RPM - steady) / RPM == pytest.approx(2.25, rel=1e-12)
    assert steady / RPM == pytest.approx(87.75, rel=1e-12)
    # At the reference torque the speed loss is the leakage share of the reference speed.
    assert rotation.steady_speed_rad_s(90 * RPM, 12e3, gain) == pytest.approx(0.95 * 90 * RPM)
    assert rotation.steady_speed_rad_s(1.0, 1e9, gain) == 0.0


def test_rotation_step_settles_at_the_steady_speed() -> None:
    gain = rotation.droop_gain_nm_s(12e3, 0.95, 90 * RPM)
    omega = 0.0
    for _ in range(2000):
        omega, torque, limited = rotation.rotation_step(
            omega, 90 * RPM, 6e3, gain, 40.0, 0.0, 0.005
        )
    assert omega / RPM == pytest.approx(87.75, rel=1e-9)
    assert torque == pytest.approx(6e3, rel=1e-9) and not limited


def test_a_load_above_the_available_torque_stops_the_head() -> None:
    gain = rotation.droop_gain_nm_s(12e3, 0.95, 90 * RPM)
    omega = 90 * RPM
    for _ in range(4000):
        omega, torque, limited = rotation.rotation_step(
            omega, 90 * RPM, 15e3, gain, 40.0, 0.0, 0.005, torque_max_nm=12e3
        )
    assert omega == 0.0 and limited
    assert torque == 12e3  # the pressure stays at the relief value, the power is zero


def test_hydraulic_relations() -> None:
    """Eqs. H1 and H2 and their inverses."""
    args = (250e-6, 13.4, 0.9, 1.0)
    torque = rotation.head_torque_nm(100e5, *args)
    assert torque == pytest.approx(100e5 * 250e-6 * 0.9 * 13.4 / (2 * pi))
    assert rotation.pressure_difference_pa(torque, *args) == pytest.approx(100e5)
    flow = rotation.flow_for_speed_m3_s(90 * RPM, 250e-6, 13.4)
    assert flow == pytest.approx(1.5 * 250e-6 * 13.4)  # 1.5 rev/s
    assert rotation.head_speed_rad_s(flow, 250e-6, 13.4, 0.95) == pytest.approx(0.95 * 90 * RPM)


def test_first_order_lag() -> None:
    """Eq. H6: after one time constant 63.2% of a step is covered, whatever the step."""
    for dt in (0.005, 0.02):
        factor = rotation.lag_factor(dt, 0.1)
        y = 0.0
        for _ in range(round(0.1 / dt)):
            y = rotation.lag_step(y, 1.0, factor)
        assert y == pytest.approx(1.0 - exp(-1.0), rel=1e-12)
    assert rotation.lag_factor(0.005, 0.0) == 1.0


def test_the_step_function_carries_the_same_rotation_arithmetic() -> None:
    rng = np.random.default_rng(4)
    for _ in range(300):
        c = [0.0] * st.N_CONST
        c[st.C_DT] = 0.005
        c[st.C_KIND] = st.ROTARY
        c[st.C_LAG_FEED] = c[st.C_LAG_PERC] = 1.0
        c[st.C_K_HEAD] = gain = float(rng.uniform(1e3, 5e4))
        c[st.C_INERTIA] = inertia = float(rng.uniform(0.5, 50.0))
        c[st.C_ROT_DAMPING] = damping = float(rng.uniform(0.0, 5.0))
        c[st.C_T_IDLE] = idle = float(rng.uniform(0.0, 300.0))
        c[st.C_TAU_WALL] = wall = float(rng.uniform(0.0, 20.0))
        c[st.C_T_MAX] = t_max = float(rng.choice([inf, rng.uniform(100.0, 2000.0)]))
        c[st.C_P_ROT_MAX] = inf
        s = [0.0] * st.N_STATE
        s[st.S_H] = depth = float(rng.uniform(0.0, 30.0))
        s[st.S_OMEGA] = omega = float(rng.uniform(0.0, 20.0))
        u = [0.0] * st.N_INPUT
        u[st.U_OMEGA] = command = float(rng.uniform(0.0, 20.0))
        o = [0.0] * st.N_OUTPUT
        st.idle_step(s, u, c, o)
        load = idle + wall * depth
        expected, torque, limited = rotation.rotation_step(
            omega, command, load, gain, inertia, damping, 0.005
        )
        assert s[st.S_OMEGA] == pytest.approx(expected, rel=1e-12, abs=1e-12)
        if expected > 0.0:
            assert o[st.O_T_HEAD] == pytest.approx(min(torque, t_max), rel=1e-12, abs=1e-9)
        else:
            assert o[st.O_T_HEAD] <= load + 1e-9  # at rest the drive only holds the load


def test_units_of_the_reference_values() -> None:
    assert units.rpm_to_rad_s(90.0) == pytest.approx(90 * RPM)
