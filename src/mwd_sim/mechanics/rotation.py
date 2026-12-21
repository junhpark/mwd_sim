"""Rotation drive and hydraulic lags (docs/PHYSICS.md §3, eqs. H1, H2, H5, H6, H7).

Float functions for the time-domain engine. Speeds are in rad/s at the head, pressures
in Pa, torques in N·m. ``engine/step.py`` carries the same arithmetic inline; the tests
compare the two.
"""

from __future__ import annotations

from math import exp, inf, pi

TWO_PI = 2.0 * pi


def head_torque_nm(
    dp_pa: float, disp_m3_per_rev: float, ratio: float, eff_mech: float, eff_gear: float
) -> float:
    """Head torque for a pressure difference over the motor (eq. H1):
    ``Δp·V_disp·η_m·i·η_g / (2π)``."""
    return dp_pa * disp_m3_per_rev * eff_mech * ratio * eff_gear / TWO_PI


def pressure_difference_pa(
    torque_nm: float, disp_m3_per_rev: float, ratio: float, eff_mech: float, eff_gear: float
) -> float:
    """Pressure difference over the motor for a head torque (inverse of eq. H1)."""
    return torque_nm * TWO_PI / (disp_m3_per_rev * eff_mech * ratio * eff_gear)


def head_speed_rad_s(
    flow_m3_s: float, disp_m3_per_rev: float, ratio: float, eff_vol: float = 1.0
) -> float:
    """Head speed for a motor flow (eq. H2): ``Q·η_v / (V_disp·i)`` revolutions per
    second, returned in rad/s."""
    return TWO_PI * flow_m3_s * eff_vol / (disp_m3_per_rev * ratio)


def flow_for_speed_m3_s(omega_rad_s: float, disp_m3_per_rev: float, ratio: float) -> float:
    """Motor flow of a no-load head speed (inverse of eq. H2 with ``η_v = 1``)."""
    return omega_rad_s / TWO_PI * disp_m3_per_rev * ratio


def torque_avail_nm(omega_rad_s: float, torque_max_nm: float, power_max_w: float = inf) -> float:
    """Available head torque (eq. H5): ``min(T_max, P_max / ω)``. ``inf`` switches a
    bound off; at standstill only the torque bound counts."""
    if power_max_w == inf or omega_rad_s <= 0.0:
        return torque_max_nm
    by_power = power_max_w / omega_rad_s
    return by_power if by_power < torque_max_nm else torque_max_nm


def lag_factor(dt_s: float, tau_s: float) -> float:
    """Share of the way to the input that a first-order lag covers in one step
    (eq. H6): ``1 − exp(−Δt/τ)``; 1 without a lag."""
    return 1.0 if tau_s <= 0.0 else 1.0 - exp(-dt_s / tau_s)


def lag_step(y: float, u_sat: float, factor: float) -> float:
    """First-order lag (eq. H6): ``y + (1 − exp(−Δt/τ))·(u_sat − y)``."""
    return y + factor * (u_sat - y)


def droop_gain_nm_s(torque_ref_nm: float, eff_vol: float, omega_ref_rad_s: float) -> float:
    """Slope ``K_h`` of the head torque against the speed loss (eq. H7):
    ``T_ref / ((1 − η_v)·ω_ref)``."""
    return torque_ref_nm / ((1.0 - eff_vol) * omega_ref_rad_s)


def steady_speed_rad_s(
    omega_cmd_rad_s: float, torque_load_nm: float, gain_nm_s: float, damping_nms: float = 0.0
) -> float:
    """Steady head speed under a load below the available torque (eq. H7):
    ``(K_h·ω_cmd − T_load) / (K_h + b)``, not below zero."""
    omega = (gain_nm_s * omega_cmd_rad_s - torque_load_nm) / (gain_nm_s + damping_nms)
    return omega if omega > 0.0 else 0.0


def rotation_step(
    omega_rad_s: float,
    omega_cmd_rad_s: float,
    torque_load_nm: float,
    gain_nm_s: float,
    inertia_kgm2: float,
    damping_nms: float,
    dt_s: float,
    torque_max_nm: float = inf,
    power_max_w: float = inf,
) -> tuple[float, float, bool]:
    """One implicit step of the head speed (eqs. H3, H7).

    Returns the new speed, the head torque and whether the drive ran at its available
    torque. The load only resists: a head at rest stays at rest while the drive cannot
    carry the load, and the head torque is then what the drive can give.
    """
    omega = (inertia_kgm2 * omega_rad_s + dt_s * (gain_nm_s * omega_cmd_rad_s - torque_load_nm)) / (
        inertia_kgm2 + dt_s * (gain_nm_s + damping_nms)
    )
    if omega < 0.0:
        omega = 0.0
    torque = gain_nm_s * (omega_cmd_rad_s - omega)
    avail = torque_avail_nm(omega, torque_max_nm, power_max_w)
    limited = torque > avail
    if limited:
        torque = avail
        omega = (inertia_kgm2 * omega_rad_s + dt_s * (avail - torque_load_nm)) / (
            inertia_kgm2 + dt_s * damping_nms
        )
        if omega < 0.0:
            omega = 0.0
    if torque < 0.0:
        torque = 0.0
    return omega, torque, limited
