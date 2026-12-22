"""Axial force from the feed cylinder to the bit (docs/PHYSICS.md §2, eqs. A1 to A6).

The drilling direction is positive. All functions are pure. Eqs. A1 to A4 accept
scalars or arrays in SI units; the contact step of the time-domain engine (eqs. A5,
A6) works on floats.
"""

from __future__ import annotations

from collections.abc import Callable
from math import sqrt

import numpy as np
from numpy.typing import ArrayLike

from mwd_sim.units import G_M_S2


def cylinder_force_n(
    p_a_pa: ArrayLike, p_b_pa: ArrayLike, area_a_m2: float, area_b_m2: float
) -> np.ndarray:
    """Feed cylinder force (eq. A1): ``p_A·A_A − p_B·A_B``."""
    return np.asarray(p_a_pa, dtype=float) * area_a_m2 - np.asarray(p_b_pa, dtype=float) * area_b_m2


def feed_force_n(f_cyl_n: ArrayLike, ratio: float, efficiency: float, loss_n: float) -> np.ndarray:
    """Force delivered by the feed (eq. A2): ``r_F·η_F·F_cyl − F_loss``."""
    return ratio * efficiency * np.asarray(f_cyl_n, dtype=float) - loss_n


def bit_force_n(
    f_feed_n: ArrayLike,
    m_eff_kg: ArrayLike,
    theta_deg: float,
    drag_n: ArrayLike = 0.0,
    accel_m_s2: ArrayLike = 0.0,
    includes_weight: bool = False,
) -> np.ndarray:
    """Axial force balance at the bit (eq. A3).

    ``F_feed + m_eff·g·cosθ − F_drag − m_eff·a`` with ``θ`` from vertical down. If the
    force reading already contains the string weight (``includes_weight``) the gravity
    term is not added again.
    """
    mass = np.asarray(m_eff_kg, dtype=float)
    gravity = 0.0 if includes_weight else mass * G_M_S2 * np.cos(np.deg2rad(theta_deg))
    return (
        np.asarray(f_feed_n, dtype=float)
        + gravity
        - np.asarray(drag_n, dtype=float)
        - mass * np.asarray(accel_m_s2, dtype=float)
    )


def wob_n(f_bit_n: ArrayLike) -> np.ndarray:
    """Weight on bit while the bit is on bottom (eq. A4): ``max(0, F_bit*)``."""
    return np.maximum(np.asarray(f_bit_n, dtype=float), 0.0)


def supply_pressure_pa(
    f_cyl_n: ArrayLike, p_b_pa: ArrayLike, area_a_m2: float, area_b_m2: float
) -> np.ndarray:
    """Supply pressure for a cylinder force (inverse of eq. A1), not below zero."""
    p_a = (np.asarray(f_cyl_n, dtype=float) + np.asarray(p_b_pa, dtype=float) * area_b_m2) / (
        area_a_m2
    )
    return np.maximum(p_a, 0.0)


def cylinder_force_for_feed_n(
    f_feed_n: ArrayLike, ratio: float, efficiency: float, loss_n: float
) -> np.ndarray:
    """Cylinder force for a feed force (inverse of eq. A2)."""
    return (np.asarray(f_feed_n, dtype=float) + loss_n) / (ratio * efficiency)


def feed_force_for_bit_n(
    f_bit_n: ArrayLike,
    m_eff_kg: ArrayLike,
    theta_deg: float,
    drag_n: ArrayLike = 0.0,
    includes_weight: bool = False,
) -> np.ndarray:
    """Feed force for a bit force at steady advance (inverse of eq. A3 with ``a = 0``)."""
    mass = np.asarray(m_eff_kg, dtype=float)
    gravity = 0.0 if includes_weight else mass * G_M_S2 * np.cos(np.deg2rad(theta_deg))
    return np.asarray(f_bit_n, dtype=float) - gravity + np.asarray(drag_n, dtype=float)


def rod_joints(
    md_m: ArrayLike, first_rod_length_m: float | None, rod_length_m: float | None
) -> np.ndarray:
    """Number of rod connections made before the bit reaches ``md_m``.

    The first connection is at ``first_rod_length_m``, the following ones every
    ``rod_length_m``. A single-pass string (``rod_length_m`` None) has none.
    """
    md = np.asarray(md_m, dtype=float)
    if rod_length_m is None:
        return np.zeros(md.shape, dtype=int)
    first = rod_length_m if first_rod_length_m is None else first_rod_length_m
    if first == rod_length_m:  # same arithmetic as Phase 1
        return np.floor(md / rod_length_m).astype(int)
    return np.where(md >= first, 1 + np.floor((md - first) / rod_length_m), 0).astype(int)


def rod_count(
    md_m: ArrayLike, first_rod_length_m: float | None, rod_length_m: float | None
) -> np.ndarray:
    """Number of rods in the string with the bit at ``md_m``: one more than the joints."""
    return 1 + rod_joints(md_m, first_rod_length_m, rod_length_m)


def string_length_m(
    count: ArrayLike, first_rod_length_m: float | None, rod_length_m: float | None, md_m: ArrayLike
) -> np.ndarray:
    """Length of rod in the string; a single-pass string is as long as the hole is deep."""
    if rod_length_m is None:
        return np.asarray(md_m, dtype=float)
    first = rod_length_m if first_rod_length_m is None else first_rod_length_m
    return first + (np.asarray(count, dtype=float) - 1.0) * rod_length_m


def effective_mass_kg(
    string_length: ArrayLike, rod_mass_kg_per_m: float, bit_mass_kg: float, hammer_mass_kg: float
) -> np.ndarray:
    """Mass hanging below the force boundary: rods, bit and (DTH) hammer."""
    return np.asarray(string_length, dtype=float) * rod_mass_kg_per_m + bit_mass_kg + hammer_mass_kg


# ------------------------------------------------- dynamic contact (eqs. A5, A6)

_BISECTION_STEPS = 80


def contact_damping_n_s_per_m(
    stiffness_n_per_m: float, damping_ratio: float, mass_kg: float
) -> float:
    """Damping of the contact (eq. A6): ``c = 2·ζ·sqrt(k·m_move)``."""
    return 2.0 * damping_ratio * sqrt(stiffness_n_per_m * mass_kg)


def step_stiffness_n_s_per_m(
    stiffness_n_per_m: float, damping_n_s_per_m: float, dt_s: float
) -> float:
    """``K = k·Δt + c`` of eq. A6."""
    return stiffness_n_per_m * dt_s + damping_n_s_per_m


def bisect_force_n(
    rate_m_s: Callable[[float], float], lhs: float, k_rate: float, rhs: float
) -> float:
    """Root ``F >= 0`` of ``lhs·F + k_rate·rate(F) = rhs`` by bisection, for a rate that
    does not fall when the force rises. 0 if the right side is not positive or the rate
    without force already balances it."""
    if rhs <= 0.0 or k_rate * rate_m_s(0.0) >= rhs:
        return 0.0
    low, high = 0.0, rhs / lhs
    for _ in range(_BISECTION_STEPS):
        mid = 0.5 * (low + high)
        if lhs * mid + k_rate * rate_m_s(mid) > rhs:
            high = mid
        else:
            low = mid
    return 0.5 * (low + high)


def contact_force_n(
    rate_m_s: Callable[[float], float],
    stiffness_n_per_m: float,
    damping_n_s_per_m: float,
    mass_kg: float,
    dt_s: float,
    overlap_m: float,
    speed_m_s: float,
    drive_force_n: float,
) -> float:
    """Contact force of one backward-Euler step (eq. A6): the root of

    ``F_c·(1 + K·Δt/m_move) + K·v_new(F_c) = k·δ + K·(v + Δt·F_drive/m_move)``.

    ``overlap_m`` is ``δ = x − h``; without overlap there is no contact and no force.
    """
    if overlap_m <= 0.0:
        return 0.0
    k_step = step_stiffness_n_s_per_m(stiffness_n_per_m, damping_n_s_per_m, dt_s)
    rhs = stiffness_n_per_m * overlap_m + k_step * (speed_m_s + dt_s * drive_force_n / mass_kg)
    return bisect_force_n(rate_m_s, 1.0 + k_step * dt_s / mass_kg, k_step, rhs)


def contact_force_at_speed_n(
    rate_m_s: Callable[[float], float],
    stiffness_n_per_m: float,
    damping_n_s_per_m: float,
    dt_s: float,
    overlap_m: float,
    speed_new_m_s: float,
) -> float:
    """Contact force of a step whose end speed is given (the feed runs at its speed
    limit): the root of ``F_c + K·v_new(F_c) = k·δ + K·v'`` (eq. A6 with ``v'`` fixed)."""
    if overlap_m <= 0.0:
        return 0.0
    k_step = step_stiffness_n_s_per_m(stiffness_n_per_m, damping_n_s_per_m, dt_s)
    return bisect_force_n(
        rate_m_s, 1.0, k_step, stiffness_n_per_m * overlap_m + k_step * speed_new_m_s
    )


def drive_force_at_speed_n(
    contact_force_n: float, mass_kg: float, speed_m_s: float, speed_new_m_s: float, dt_s: float
) -> float:
    """Drive force that the feed really delivered in a step that ended at a given speed
    (eq. A6): ``F_drive = F_c + m_move·(v' − v) / Δt``. At the speed limit it is below
    the force of the commanded pressure, which is why the feed pressure reads low
    during a free advance."""
    return contact_force_n + mass_kg * (speed_new_m_s - speed_m_s) / dt_s


def supply_pressure_for_drive_pa(
    drive_force_n: float,
    m_eff_kg: float,
    gravity_along_m_s2: float,
    drag_n: float,
    ratio_efficiency: float,
    loss_n: float,
    return_pressure_pa: float,
    area_a_m2: float,
    area_b_m2: float,
) -> float:
    """Feed supply pressure for a drive force (inverse of eqs. A1 to A3), not below
    zero. ``gravity_along_m_s2`` is ``g·cosθ``, or 0 if the force reading already
    contains the string weight."""
    f_feed = drive_force_n - m_eff_kg * gravity_along_m_s2 + drag_n
    f_cyl = (f_feed + loss_n) / ratio_efficiency
    p_a = (f_cyl + return_pressure_pa * area_b_m2) / area_a_m2
    return p_a if p_a > 0.0 else 0.0
