"""Minimum curvature between survey stations (docs/PHYSICS.md §12, eq. T2).

Pure functions on arrays, and :class:`Trajectory`, a hole path through stations.
Angles follow docs/PHYSICS.md §1.1: ``theta`` from vertical down, azimuth clockwise
from north, coordinates east-north-up.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Below this angle between two tangents the arc is treated as a straight line.
_SMALL_ANGLE_RAD = 1.0e-9


def tangents(theta_deg: np.ndarray, az_deg: np.ndarray) -> np.ndarray:
    """Unit tangents (n, 3) in ENU (eq. T1)."""
    theta = np.deg2rad(np.asarray(theta_deg, dtype=float))
    az = np.deg2rad(np.asarray(az_deg, dtype=float))
    return np.stack(
        [np.sin(theta) * np.sin(az), np.sin(theta) * np.cos(az), -np.cos(theta)], axis=-1
    )


def angles_deg(tangent: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Inclination and azimuth of unit tangents (inverse of eq. T1). The azimuth of a
    vertical hole is zero."""
    t = np.asarray(tangent, dtype=float)
    theta = np.degrees(np.arccos(np.clip(-t[..., 2], -1.0, 1.0)))
    horizontal = np.hypot(t[..., 0], t[..., 1])
    az = np.where(horizontal > 1e-12, np.degrees(np.arctan2(t[..., 0], t[..., 1])) % 360.0, 0.0)
    return theta, az


def bend_angle_rad(t1: np.ndarray, t2: np.ndarray) -> np.ndarray:
    """Angle ``β`` between two unit tangents (eq. T2)."""
    dot = np.sum(np.asarray(t1, dtype=float) * np.asarray(t2, dtype=float), axis=-1)
    return np.arccos(np.clip(dot, -1.0, 1.0))


def min_curvature_step(ds_m: np.ndarray, t1: np.ndarray, t2: np.ndarray) -> np.ndarray:
    """Displacement between two stations ``ds_m`` apart along the hole with unit
    tangents ``t1`` and ``t2`` (eq. T2): ``Δr = Δs·(t₁ + t₂)·tan(β/2)/β``, and
    ``Δs·(t₁ + t₂)/2`` as ``β → 0``."""
    t1 = np.asarray(t1, dtype=float)
    t2 = np.asarray(t2, dtype=float)
    beta = bend_angle_rad(t1, t2)
    small = beta < _SMALL_ANGLE_RAD
    safe = np.where(small, 1.0, beta)
    factor = np.where(small, 0.5, np.tan(safe / 2.0) / safe)
    return (np.asarray(ds_m, dtype=float) * factor)[..., None] * (t1 + t2)


def station_positions(collar_m: np.ndarray, md_m: np.ndarray, tangent: np.ndarray) -> np.ndarray:
    """Coordinates (n, 3) of stations at depths ``md_m`` with the given unit tangents;
    the first station is at ``collar_m``."""
    md = np.asarray(md_m, dtype=float)
    t = np.asarray(tangent, dtype=float)
    steps = min_curvature_step(np.diff(md), t[:-1], t[1:])
    return np.asarray(collar_m, dtype=float) + np.concatenate(
        [np.zeros((1, 3)), np.cumsum(steps, axis=0)]
    )


def slerp(t1: np.ndarray, t2: np.ndarray, fraction: np.ndarray) -> np.ndarray:
    """Unit tangent a share of the way along the arc from ``t1`` to ``t2``."""
    t1 = np.asarray(t1, dtype=float)
    t2 = np.asarray(t2, dtype=float)
    f = np.asarray(fraction, dtype=float)[..., None]
    beta = bend_angle_rad(t1, t2)[..., None]
    small = beta < _SMALL_ANGLE_RAD
    safe = np.where(small, 1.0, beta)
    arc = (np.sin((1.0 - f) * safe) * t1 + np.sin(f * safe) * t2) / np.sin(safe)
    line = (1.0 - f) * t1 + f * t2
    out = np.where(small, line, arc)
    return out / np.linalg.norm(out, axis=-1, keepdims=True)


@dataclass(frozen=True)
class Trajectory:
    """Path of a hole through stations: circular arcs between them (eq. T2)."""

    md_m: np.ndarray  # (n,), from 0 at the collar
    tangent: np.ndarray  # (n, 3)
    xyz_m: np.ndarray  # (n, 3)

    @classmethod
    def from_stations(
        cls, collar_m: tuple[float, float, float], md_m: np.ndarray, tangent: np.ndarray
    ) -> Trajectory:
        md = np.asarray(md_m, dtype=float)
        t = np.asarray(tangent, dtype=float)
        return cls(md, t, station_positions(np.asarray(collar_m, dtype=float), md, t))

    def _segment(self, md_m: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        md = np.asarray(md_m, dtype=float)
        i = np.clip(np.searchsorted(self.md_m, md, side="right") - 1, 0, len(self.md_m) - 2)
        length = self.md_m[i + 1] - self.md_m[i]
        return md, i, (md - self.md_m[i]) / length

    def tangent_at(self, md_m: np.ndarray) -> np.ndarray:
        """Unit tangents (m, 3) at depths along the hole."""
        _, i, fraction = self._segment(md_m)
        return slerp(self.tangent[i], self.tangent[i + 1], fraction)

    def points(self, md_m: np.ndarray) -> np.ndarray:
        """Coordinates (m, 3) at depths along the hole."""
        md, i, fraction = self._segment(md_m)
        here = slerp(self.tangent[i], self.tangent[i + 1], fraction)
        return self.xyz_m[i] + min_curvature_step(md - self.md_m[i], self.tangent[i], here)
