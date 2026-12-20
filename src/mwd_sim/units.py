"""Unit conversion constants and helpers.

Internal calculations use SI units (m, s, kg, N, Pa, rad/s, W). Field units appear
only at the input/output boundary (docs/PHYSICS.md §1.2). Rotation is carried in
rad/s; pressures are gauge unless a name says ``abs``.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike

PA_PER_MPA = 1.0e6
PA_PER_BAR = 1.0e5
N_PER_KN = 1.0e3
M_PER_MM = 1.0e-3
S_PER_MIN = 60.0
RAD_PER_REV = 2.0 * np.pi
M3_S_PER_L_MIN = 1.0 / 60000.0
G_M_S2 = 9.80665  # standard gravity
ATM_PA = 101325.0  # standard atmosphere, the default local atmospheric pressure

# Imperial conversions used by eq. R1 (Bauer and Calder 1967).
PA_PER_PSI = 6894.757
N_PER_LBF = 4.448222
M_PER_INCH = 0.0254
M_PER_FT = 0.3048
S_PER_HOUR = 3600.0


def mpa_to_pa(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) * PA_PER_MPA


def pa_to_mpa(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) / PA_PER_MPA


def bar_to_pa(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) * PA_PER_BAR


def pa_to_bar(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) / PA_PER_BAR


def kn_to_n(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) * N_PER_KN


def n_to_kn(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) / N_PER_KN


def rpm_to_rps(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) / S_PER_MIN


def rps_to_rpm(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) * S_PER_MIN


def rpm_to_rad_s(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) * (RAD_PER_REV / S_PER_MIN)


def rad_s_to_rpm(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) * (S_PER_MIN / RAD_PER_REV)


def rad_s_to_rps(x: ArrayLike) -> np.ndarray:
    """Angular speed to revolutions per second (``n`` in docs/PHYSICS.md)."""
    return np.asarray(x, dtype=float) / RAD_PER_REV


def gauge_to_abs(p_gauge_pa: ArrayLike, atm_pa: float = ATM_PA) -> np.ndarray:
    """Absolute pressure = gauge pressure + local atmospheric pressure."""
    return np.asarray(p_gauge_pa, dtype=float) + atm_pa


def abs_to_gauge(p_abs_pa: ArrayLike, atm_pa: float = ATM_PA) -> np.ndarray:
    return np.asarray(p_abs_pa, dtype=float) - atm_pa


def l_per_min_to_m3_per_s(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) * M3_S_PER_L_MIN


def m_per_min_to_m_per_s(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) / S_PER_MIN


def m_per_s_to_m_per_min(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) * S_PER_MIN


def mm_to_m(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) * M_PER_MM


def pa_to_kpsi(x: ArrayLike) -> np.ndarray:
    """Pressure or strength in thousands of psi (eq. R1 input)."""
    return np.asarray(x, dtype=float) / (1000.0 * PA_PER_PSI)


def n_to_klbf(x: ArrayLike) -> np.ndarray:
    """Force in thousands of pounds-force (eq. R1 input)."""
    return np.asarray(x, dtype=float) / (1000.0 * N_PER_LBF)


def klbf_to_n(x: ArrayLike) -> np.ndarray:
    """Force from thousands of pounds-force (tool tables) to N."""
    return np.asarray(x, dtype=float) * (1000.0 * N_PER_LBF)


def m_to_inch(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float) / M_PER_INCH


def ft_per_h_to_m_per_s(x: ArrayLike) -> np.ndarray:
    """Penetration rate from ft/h (eq. R1 output) to m/s."""
    return np.asarray(x, dtype=float) * M_PER_FT / S_PER_HOUR
