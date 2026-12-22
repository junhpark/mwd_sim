"""``kit_v1`` models for one point: eqs. M1 to M3 on floats (docs/PHYSICS.md §9).

The time-domain engine calls these inside its time loop, where arrays would cost more
than the arithmetic. They compute the same values as the array functions of
``rotary_kit_v1`` and ``percussive_kit_v1``; ``tests/test_kernel.py`` compares the two.
All arguments and results are floats in SI units.
"""

from __future__ import annotations

from math import exp, pi

TWO_PI = 2.0 * pi
ROTARY, PERCUSSIVE = 0, 1  # model kinds of :func:`rate_m_s`


def load_ratio(wob_n: float, f0_n: float, f_ref_n: float) -> float:
    """Load above the indentation threshold (eq. M1): ``max(0, (WOB − F0) / F_ref)``."""
    x = (wob_n - f0_n) / f_ref_n
    return x if x > 0.0 else 0.0


def penetration_per_rev_m(x: float, d0_m: float, a: float, b: float, eta: float = 1.0) -> float:
    """Penetration per revolution (eq. M1): ``d0·x^a / (1 + b·x^a)·η`` with
    ``η = g_speed·η_clear·η_wear``."""
    if x <= 0.0:
        return 0.0
    xa = x if a == 1.0 else x**a
    return d0_m * xa / (1.0 + b * xa) * eta


def rotary_rate_m_s(rot_speed_rad_s: float, d_rev_m: float) -> float:
    """Penetration rate (eq. M1): ``n·d_rev``."""
    return rot_speed_rad_s / TWO_PI * d_rev_m


def rotary_torque_nm(
    wob_n: float,
    bit_d_m: float,
    k_cut_pa: float,
    area_m2: float,
    d_rev_m: float,
    mu_roll: float,
    torque_debris_nm: float = 0.0,
) -> float:
    """Torque that a roller-cone bit needs (eq. M1):
    ``μ_roll·WOB·D / 2 + k_cut·A·d_rev / (2π) + T_debris``."""
    wob = wob_n if wob_n > 0.0 else 0.0
    return mu_roll * wob * bit_d_m / 2.0 + k_cut_pa * area_m2 * d_rev_m / TWO_PI + torque_debris_nm


def gauge_travel_m(bit_d_m: float, rot_speed_rad_s: float, freq_hz: float) -> float:
    """Travel of the bit gauge between two blows (eq. W4): ``π·D·n / f``."""
    return pi * bit_d_m * rot_speed_rad_s / TWO_PI / freq_hz


def index_factor(
    bit_d_m: float, rot_speed_rad_s: float, freq_hz: float, s_opt_m: float, sigma_s_m: float
) -> float:
    """Indexing factor (eq. M2): ``exp(−(s_gauge − s_opt)² / (2·σ_s²))``; 0 without blows
    or without rotation."""
    if freq_hz <= 0.0 or rot_speed_rad_s <= 0.0:
        return 0.0
    s = gauge_travel_m(bit_d_m, rot_speed_rad_s, freq_hz)
    return exp(-((s - s_opt_m) ** 2) / (2.0 * sigma_s_m**2))


def blow_volume_m3(
    e_abs_j: float, e_threshold_j: float, s_break_pa: float, g_index: float, eta: float = 1.0
) -> float:
    """Rock volume broken by one blow (eq. M2):
    ``max(0, E_abs − E_threshold)·g_index·η / S_break`` with ``η = η_clear·η_wear``."""
    excess = e_abs_j - e_threshold_j
    return excess * g_index * eta / s_break_pa if excess > 0.0 else 0.0


def percussive_rate_m_s(freq_hz: float, v_blow_m3: float, area_m2: float) -> float:
    """Penetration rate (eq. M2): ``f·V_blow / A``."""
    return freq_hz * v_blow_m3 / area_m2


def percussive_torque_nm(
    wob_n: float, bit_d_m: float, mu_perc: float, torque_wall_nm: float = 0.0
) -> float:
    """Bit torque of a percussive bit (eq. M3): ``μ_perc·WOB·D / 2 + T_wall``."""
    wob = wob_n if wob_n > 0.0 else 0.0
    return mu_perc * wob * bit_d_m / 2.0 + torque_wall_nm


def contact_efficiency(wob_n: float, eta_max: float, force_ref_n: float) -> float:
    """Contact efficiency (eq. W3): ``η_max·(1 − exp(−WOB / F_ref))``; ``η_max`` for
    ``F_ref = 0``."""
    if force_ref_n <= 0.0:
        return eta_max
    return eta_max * (1.0 - exp(-wob_n / force_ref_n)) if wob_n > 0.0 else 0.0


def rate_m_s(
    kind: int, wob_n: float, c1: float, c2: float, c3: float, c4: float, gain: float
) -> float:
    """New penetration rate as a function of the bit force with everything else of the
    step folded into five numbers. The contact solver (eq. A6) calls it several times
    per step.

    - rotary (eq. M1): ``c1 = F0``, ``c2 = F_ref``, ``c3 = a``, ``c4 = b``,
      ``gain = n·d0·η·(fracture factor)``;
    - percussive (eqs. W3, M2): ``c1 = η_max``, ``c2 = F_ref`` of the contact
      efficiency, ``c3 = E_blow·η_transfer``, ``c4 = E_threshold``,
      ``gain = f·g_index·η·(fracture factor) / (S_break·A)``.
    """
    if kind == ROTARY:
        x = (wob_n - c1) / c2
        if x <= 0.0:
            return 0.0
        xa = x if c3 == 1.0 else x**c3
        return gain * xa / (1.0 + c4 * xa)
    if c2 <= 0.0:
        excess = c3 * c1 - c4
    elif wob_n > 0.0:
        excess = c3 * c1 * (1.0 - exp(-wob_n / c2)) - c4
    else:
        return 0.0
    return gain * excess if excess > 0.0 else 0.0
