"""Specific energy (docs/PHYSICS.md §7, eqs. S1 to S5), including the rules for
leaving a value blank.

J/m3 = Pa. A value that is not defined is NaN: no advance, no rotation, no blows. The
denominator is never replaced by a small constant to produce a large number.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike

from mwd_sim import units


def area_m2(d_out_m: float, d_in_m: float = 0.0) -> float:
    """Newly removed cross-section (eq. S1): full face, or an annulus for coring and
    reaming."""
    if not 0.0 <= d_in_m < d_out_m:
        raise ValueError(
            f"diameters must satisfy 0 <= inner < outer, got inner {d_in_m} and outer {d_out_m}"
        )
    return float(np.pi * (d_out_m**2 - d_in_m**2) / 4.0)


def _valid_rate(v_m_s: ArrayLike, v_min_m_s: float) -> tuple[np.ndarray, np.ndarray]:
    v = np.asarray(v_m_s, dtype=float)
    return v, (v > 0.0) & (v >= v_min_m_s)


def mse_rot_pa(
    wob_n: ArrayLike,
    torque_nm: ArrayLike,
    rot_speed_rad_s: ArrayLike,
    v_m_s: ArrayLike,
    area: float,
    v_min_m_s: float = 0.0,
) -> np.ndarray:
    """Rotary mechanical specific energy (eq. S2): ``WOB / A + 2π·n·T / (A·v)``.

    No impact term. NaN where ``v <= 0`` or below ``v_min_m_s``, the slowest rate that
    the speed resolution and the window can resolve.
    """
    v, valid = _valid_rate(v_m_s, v_min_m_s)
    power_rot = np.asarray(torque_nm, dtype=float) * np.asarray(rot_speed_rad_s, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        value = np.asarray(wob_n, dtype=float) / area + power_rot / (area * v)
    return np.where(valid, value, np.nan)


def se_perc_pa(
    wob_n: ArrayLike,
    torque_nm: ArrayLike,
    rot_speed_rad_s: ArrayLike,
    blow_energy_j: ArrayLike,
    freq_hz: ArrayLike,
    v_m_s: ArrayLike,
    area: float,
    v_min_m_s: float = 0.0,
) -> np.ndarray:
    """Percussive specific energy (eq. S3): ``(WOB·v + ω·T + E_bit·f) / (A·v)``.

    ``blow_energy_j`` is the energy at the bit. With the output of the hammer instead
    the result is an apparent, input-side value and has to be named so.
    """
    v, valid = _valid_rate(v_m_s, v_min_m_s)
    power = (
        np.asarray(wob_n, dtype=float) * v
        + np.asarray(torque_nm, dtype=float) * np.asarray(rot_speed_rad_s, dtype=float)
        + np.asarray(blow_energy_j, dtype=float) * np.asarray(freq_hz, dtype=float)
    )
    with np.errstate(divide="ignore", invalid="ignore"):
        value = power / (area * v)
    return np.where(valid, value, np.nan)


def se_bin_pa(work_j: ArrayLike, volume_new_m3: ArrayLike) -> np.ndarray:
    """Specific energy of an interval (eq. S4): work delivered over the new volume.

    ``work_j`` is the integral of the instantaneous power, not a product of means.
    NaN without new volume, and where the work is not a valid input (negative or NaN).
    """
    work = np.asarray(work_j, dtype=float)
    volume = np.asarray(volume_new_m3, dtype=float)
    valid = (volume > 0.0) & (work >= 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(valid, work / volume, np.nan)


def depth_per_rev_m(v_m_s: ArrayLike, rot_speed_rad_s: ArrayLike) -> np.ndarray:
    """Advance per revolution (eq. S5): ``v / n``; NaN without rotation."""
    n = units.rad_s_to_rps(rot_speed_rad_s)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(n > 0, np.asarray(v_m_s, dtype=float) / n, np.nan)


def depth_per_blow_m(v_m_s: ArrayLike, freq_hz: ArrayLike) -> np.ndarray:
    """Advance per blow (eq. S5): ``v / f``; NaN without blows."""
    f = np.asarray(freq_hz, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(f > 0, np.asarray(v_m_s, dtype=float) / f, np.nan)
