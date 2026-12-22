"""Impact energy from the hammer to the bit (docs/PHYSICS.md §4, eqs. W1 to W5).

All functions are pure and accept scalars or arrays in SI units. Rotation speeds are
in rad/s.
"""

from __future__ import annotations

from math import exp, sqrt

import numpy as np
from numpy.typing import ArrayLike

from mwd_sim import units


def impact_power_w(blow_energy_j: ArrayLike, freq_hz: ArrayLike) -> np.ndarray:
    """Impact power at the hammer (eq. W1): ``E_blow·f``."""
    return np.asarray(blow_energy_j, dtype=float) * np.asarray(freq_hz, dtype=float)


def blow_energy_from_power_j(power_w: ArrayLike, freq_hz: ArrayLike) -> np.ndarray:
    """Energy of one blow from a rated power and frequency (eq. W1): ``P_h / f``."""
    return np.asarray(power_w, dtype=float) / np.asarray(freq_hz, dtype=float)


def blow_energy_j(
    pressure_pa: ArrayLike, energy_rated_j: float, pressure_rated_pa: float
) -> np.ndarray:
    """Blow energy at an impact pressure (eq. W5, assumed): ``E_rated·(p / p_rated)``."""
    ratio = np.maximum(np.asarray(pressure_pa, dtype=float), 0.0) / pressure_rated_pa
    return energy_rated_j * ratio


def blow_freq_hz(
    pressure_pa: ArrayLike, freq_rated_hz: float, pressure_rated_pa: float
) -> np.ndarray:
    """Blow frequency at an impact pressure (eq. W5, assumed): ``f_rated·sqrt(p / p_rated)``."""
    ratio = np.maximum(np.asarray(pressure_pa, dtype=float), 0.0) / pressure_rated_pa
    return freq_rated_hz * np.sqrt(ratio)


def rod_transfer(
    rod_length_m: ArrayLike,
    n_joints: ArrayLike,
    attenuation_per_m: float,
    joint_efficiency: float,
) -> np.ndarray:
    """Share of the impact energy that reaches the bit through the rods (eq. W2):
    ``exp(−α_E·L)·η_joint^n`` for joints of equal efficiency.

    A DTH hammer sits at the bottom of the hole: use :func:`transfer_efficiency`, which
    returns 1 for it.
    """
    length = np.asarray(rod_length_m, dtype=float)
    joints = np.asarray(n_joints, dtype=float)
    return np.exp(-attenuation_per_m * length) * joint_efficiency**joints


def transfer_efficiency(
    method: str,
    rod_length_m: ArrayLike,
    n_joints: ArrayLike,
    attenuation_per_m: float,
    joint_efficiency: float,
) -> np.ndarray:
    """Eq. W2 for a top hammer; 1 for a DTH hammer, whose piston strikes the bit."""
    if method == "DTH":
        return np.ones(np.broadcast(rod_length_m, n_joints).shape)
    return rod_transfer(rod_length_m, n_joints, attenuation_per_m, joint_efficiency)


def contact_efficiency(wob_n: ArrayLike, eta_max: float, force_ref_n: float) -> np.ndarray:
    """Contact efficiency between bit and rock as a function of the bit force
    (``η_contact`` of eq. W3; the form is an assumption, docs/PHYSICS.md §14):
    ``η_max·(1 − exp(−WOB / F_ref))``.

    Without bit force the bit floats and nothing is absorbed; well above ``F_ref`` the
    efficiency saturates at ``η_max``. ``F_ref = 0`` switches the dependence off.
    """
    wob = np.maximum(np.asarray(wob_n, dtype=float), 0.0)
    if force_ref_n <= 0.0:
        return np.full(wob.shape, eta_max)
    return eta_max * (1.0 - np.exp(-wob / force_ref_n))


def absorbed_energy_j(
    blow_energy: ArrayLike, eta_transfer: ArrayLike, eta_contact: ArrayLike
) -> np.ndarray:
    """Energy of one blow absorbed at the bit (eqs. W2, W3 per blow)."""
    return (
        np.asarray(blow_energy, dtype=float)
        * np.asarray(eta_transfer, dtype=float)
        * np.asarray(eta_contact, dtype=float)
    )


def index_angle_deg(rot_speed_rad_s: ArrayLike, freq_hz: ArrayLike) -> np.ndarray:
    """Rotation between two blows in degrees (eq. W4): ``360·n / f``; NaN without blows."""
    n = units.rad_s_to_rps(rot_speed_rad_s)
    f = np.asarray(freq_hz, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(f > 0, 360.0 * n / f, np.nan)


def gauge_travel_m(bit_d_m: float, rot_speed_rad_s: ArrayLike, freq_hz: ArrayLike) -> np.ndarray:
    """Travel of the bit gauge between two blows (eq. W4): ``π·D·n / f``; NaN without
    blows."""
    n = units.rad_s_to_rps(rot_speed_rad_s)
    f = np.asarray(freq_hz, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(f > 0, np.pi * bit_d_m * n / f, np.nan)


# ------------------------------------------------------------------ float versions
# The time-domain engine evaluates these once per step (docs/PHASE3.md, design 2).


def blow_energy_float_j(
    pressure_pa: float, energy_rated_j: float, pressure_rated_pa: float
) -> float:
    """Eq. W5 (and D8 with the effective pressure difference) for one value."""
    return energy_rated_j * pressure_pa / pressure_rated_pa if pressure_pa > 0.0 else 0.0


def blow_freq_float_hz(pressure_pa: float, freq_rated_hz: float, pressure_rated_pa: float) -> float:
    """Eq. W5 (and D8) for one value."""
    return freq_rated_hz * sqrt(pressure_pa / pressure_rated_pa) if pressure_pa > 0.0 else 0.0


def rod_transfer_float(
    rod_length_m: float, n_joints: int, attenuation_per_m: float, joint_efficiency: float
) -> float:
    """Eq. W2 for one value: ``exp(−α_E·L)·η_joint^n``."""
    return exp(-attenuation_per_m * rod_length_m) * joint_efficiency**n_joints
