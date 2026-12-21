"""Reference calculations of the design basis (docs/PHYSICS.md §13).

The formulas are written inline with the standard library on purpose: this file
pins the numbers before the package implements them. Phase 2 (docs/PHASE2.md,
T5 to T7) adds tests that reproduce the same numbers through package functions. The
time-domain values (eqs. A6, H7, C2 and C3) are for Phase 3 (docs/PHASE3.md).
"""

from __future__ import annotations

import csv
from math import cos, exp, isclose, pi, radians, sqrt, tan
from pathlib import Path

GOLDEN_T03 = Path(__file__).parent / "data" / "kit_v1" / "synthetic_T03.csv"
G = 9.80665


def area(d_out: float, d_in: float = 0.0) -> float:
    """Eq. S1: newly removed cross-section (full face, or annulus for coring/reaming)."""
    if not 0 <= d_in < d_out:
        raise ValueError("diameters must satisfy 0 <= inner < outer")
    return pi * (d_out**2 - d_in**2) / 4


def wob(theta_deg: float) -> float:
    """Eq. A1 to A4 with the worked numbers of the design basis."""
    f_cyl = 100e5 * 20e-4 - 15e5 * 12e-4  # p_A A_A - p_B A_B
    f_feed = 1.0 * 0.9 * f_cyl - 0.0  # r_F eta_F F_cyl - carriage loss
    return max(0.0, f_feed + 200 * G * cos(radians(theta_deg)) - 1000 - 200 * 0.0)


def mse_rot_mpa(d: float, force: float, torque: float, rpm: float, v: float) -> float | None:
    """Eq. S2. Returns None where the specific energy is not defined (no advance)."""
    if v <= 0:
        return None
    n = rpm / 60
    return (force / area(d) + 2 * pi * n * torque / (area(d) * v)) / 1e6


def test_axial_force_by_attitude() -> None:
    assert isclose(100e5 * 20e-4 - 15e5 * 12e-4, 18_200)
    assert isclose(wob(90), 15_380)  # horizontal
    assert isclose(wob(0), 17_341.33, abs_tol=0.01)  # vertical down
    assert isclose(wob(180), 13_418.67, abs_tol=0.01)  # vertical up
    assert isclose(wob(0) - wob(180), 3_922.66)


def test_rotary_specific_energy_example() -> None:
    d, force, torque, rpm, v = 0.20, 100e3, 4000.0, 90.0, 0.010
    assert isclose(area(d), 0.031416, abs_tol=1e-6)
    assert isclose(force * v, 1_000)  # axial power, W
    assert isclose(torque * rpm * 2 * pi / 60, 37_699.11, abs_tol=0.01)  # rotary power, W
    assert isclose(force / area(d) / 1e6, 3.1831, abs_tol=1e-4)
    assert isclose(mse_rot_mpa(d, force, torque, rpm, v), 123.18310, abs_tol=1e-5)
    assert isclose(v / (rpm / 60) * 1e3, 6.6667, abs_tol=1e-4)  # mm per revolution
    # Halving the advance at the same load doubles the rotary part: wear alone does this too.
    assert isclose(mse_rot_mpa(d, force, torque, rpm, v / 2), 243.18310, abs_tol=1e-5)
    assert mse_rot_mpa(d, force, torque, rpm, 0.0) is None


def test_rotary_model_defaults_reproduce_the_example() -> None:
    """Eq. M1 with the repository defaults at UCS 100 MPa (docs/PHYSICS.md §9.1)."""
    ucs, d, force, n = 100e6, 0.20, 100e3, 90 / 60
    f0, f_ref = 0.005 * ucs * d**2, 0.05 * ucs * d**2
    x = max(0.0, (force - f0) / f_ref)
    d_rev = 0.020 * x**1.0 / (1 + 0.5 * x**1.0)
    torque = 0.04 * force * d / 2 + 1.08 * ucs * area(d) * d_rev / (2 * pi)
    assert isclose(x, 0.4)
    assert isclose(d_rev, 0.0066667, abs_tol=1e-7)
    assert isclose(n * d_rev, 0.010, abs_tol=1e-7)
    assert isclose(torque, 4000.0, abs_tol=0.5)


def test_top_hammer_impact_and_indexing() -> None:
    assert isclose(25_000 / 93, 268.82, abs_tol=0.01)  # J per blow at the rated point
    n, f, d = 180 / 60, 93.0, 0.045
    assert isclose(360 * n / f, 11.61, abs_tol=0.01)  # degrees per blow
    assert isclose(pi * d * n / f * 1e3, 4.56, abs_tol=0.01)  # mm at the gauge per blow
    # Eq. W2: attenuation along the string and joint losses multiply.
    assert isclose(exp(-0.01 * 10) * 0.97**3, 0.8258, abs_tol=1e-4)


def test_annulus_and_return_velocity() -> None:
    a_ann = area(0.165, 0.114)
    assert isclose(a_ann, 0.011175, abs_tol=1e-6)
    assert isclose(0.30 / a_ann, 26.84, abs_tol=0.02)
    try:
        area(0.100, 0.120)  # pipe not smaller than the hole
    except ValueError:
        pass
    else:
        raise AssertionError("invalid annulus was accepted")


def test_power_limited_torque_and_load_units() -> None:
    assert isclose(112e3 / (160 * 2 * pi / 60), 6684.5, abs_tol=0.1)  # N m at 160 rpm
    assert isclose(26_308 * G / 1e3, 257.99, abs_tol=0.01)  # kN, not to be added to pull-down
    assert isclose(16 * 4.448222, 71.17, abs_tol=0.01)
    assert isclose(35 * 4.448222, 155.69, abs_tol=0.01)


def test_depth_binning_and_delay() -> None:
    # 5 cm in 1 s, then 5 cm in 4 s: speed is new length over valid time.
    assert isclose((0.05 + 0.05) / (1 + 4), 0.02)
    assert isclose((0.05 / 1 + 0.05 / 4) / 2, 0.03125)  # the wrong way: mean of speeds
    assert isclose((0.05 + 0.05) / (1 + 4 + 5), 0.01)  # including a 5 s stop
    assert isclose(0.05 * 0.4, 0.02)  # a 0.4 s delay at 0.05 m/s shifts the log by 2 cm


def test_time_domain_reference_values() -> None:
    # Eq. A6: contact force of one step, with an advance law that is linear in the force
    # so that the root has a closed form. At steady state the root is the driving force.
    k, zeta, m_move, dt, slope, f_drive = 1e7, 1.0, 250.0, 0.005, 1e-6, 10_080.0
    big_k = k * dt + 2 * zeta * sqrt(k * m_move)
    assert isclose(big_k, 150_000)
    delta, v = f_drive / k, slope * f_drive  # steady state: spring carries the force
    rhs = k * delta + big_k * (v + dt * f_drive / m_move)
    assert isclose(rhs / (1 + big_k * dt / m_move + big_k * slope), f_drive)
    # Eq. H7: speed droop of the rotation drive under load.
    t_ref, eta_v, omega_ref = 12_000.0, 0.95, 90 * 2 * pi / 60
    k_h = t_ref / ((1 - eta_v) * omega_ref)
    droop_rpm = 6_000.0 / k_h * 60 / (2 * pi)
    assert isclose(droop_rpm, 2.25)
    assert isclose(90 - droop_rpm, 87.75)
    # Eqs. C2, C3: residual cuttings at steady state when the capacity is not reached.
    m_in, tau, m_ref = 1.2, 2.0, 48.0
    m_cut = 0.0
    for _ in range(4000):  # 20 s in steps of 0.005 s with the exact update of docs/PHYSICS.md §6
        m_cut = m_cut * exp(-0.005 / tau) + m_in * tau * (1 - exp(-0.005 / tau))
    assert isclose(m_cut, m_in * tau, rel_tol=1e-4)  # 2.4 kg
    assert isclose(1 / (1 + m_in * tau / m_ref), 0.952, abs_tol=5e-4)


def test_trajectory_offset() -> None:
    assert isclose(50 * tan(radians(1)), 0.873, abs_tol=0.001)  # 1 degree over 50 m


def test_golden_t03_percussive_profile() -> None:
    """Scenario T03: breaking resistance doubled at 8 to 10 m, tool degraded at 11 to 12 m."""
    with GOLDEN_T03.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 240
    d, f, e_abs, e_threshold, s_break = 0.045, 93.0, 110.0, 10.0, 200e6
    base = f * (e_abs - e_threshold) / area(d) / s_break  # eq. M2 without indexing limits
    assert isclose(base * 60, 1.754241, abs_tol=1e-6)
    for row in rows:
        v = base * float(row["truth_wear_eff"]) / float(row["truth_rock_ratio"])
        assert isclose(float(row["rop_m_min"]), v * 60, abs_tol=1e-6)
        assert isclose(float(row["to_m"]) - float(row["from_m"]), 0.05, abs_tol=1e-9)
    hard, worn = rows[160], rows[220]
    # The same log from two different causes: only the truth columns tell them apart.
    assert hard["rop_m_min"] == worn["rop_m_min"]
    assert (hard["truth_rock_ratio"], hard["truth_wear_eff"]) == ("2", "1")
    assert (worn["truth_rock_ratio"], worn["truth_wear_eff"]) == ("1", "0.5")
    assert isclose(float(rows[0]["rop_m_min"]), 2 * float(hard["rop_m_min"]), abs_tol=2e-6)
