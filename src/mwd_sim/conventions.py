"""Coordinate and angle conventions (docs/PHYSICS.md §1.1).

- Coordinates are east (E), north (N), up (U) in metres. Arrays hold them in this
  order; column names use the suffixes ``e_m``, ``n_m``, ``u_m``.
- Azimuth ``az_deg`` is measured clockwise from north, ``0 <= az < 360``.
- Inclination ``theta_deg`` is measured from vertical down: 0 = down, 90 =
  horizontal, 180 = up.
- Measured depth ``md_m`` is the distance from the collar along the hole axis.
"""

from __future__ import annotations

import numpy as np

AXES = ("e", "n", "u")
COORD_COLUMNS = ("e_m", "n_m", "u_m")

_ZERO_TOL = 1e-15


def tangent(theta_deg: float, az_deg: float) -> np.ndarray:
    """Unit tangent of a hole in ENU (eq. T1): ``(sinθ·sinψ, sinθ·cosψ, −cosθ)``."""
    theta, az = np.deg2rad(theta_deg), np.deg2rad(az_deg)
    vector = np.array([np.sin(theta) * np.sin(az), np.sin(theta) * np.cos(az), -np.cos(theta)])
    return np.where(np.abs(vector) < _ZERO_TOL, 0.0, vector)


def theta_from_dip(dip_deg: float) -> float:
    """Inclination from vertical down for a dip measured downward from horizontal.

    Schema 1 scenarios use ``dip_deg``; ``θ = 90° − dip_deg`` (docs/PHYSICS.md §1.1).
    """
    return 90.0 - dip_deg


def dip_from_theta(theta_deg: float) -> float:
    """Dip below horizontal for an inclination measured from vertical down."""
    return 90.0 - theta_deg


def wrap_azimuth(az_deg: float) -> float:
    """Azimuth folded into ``[0, 360)``."""
    return float(az_deg) % 360.0
