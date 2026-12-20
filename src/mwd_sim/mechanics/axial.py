"""Axial force from the feed cylinder to the bit (docs/PHYSICS.md §2, eqs. A1 to A4).

The drilling direction is positive. All functions are pure and accept scalars or
arrays in SI units.
"""

from __future__ import annotations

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
