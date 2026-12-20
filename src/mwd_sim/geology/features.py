"""Geological structures: fracture zones and voids (docs/v0/PHYSICS.md §2.4)."""

from __future__ import annotations

import numpy as np

from mwd_sim.config import FractureZoneConfig, VoidConfig


def plane_normal(strike_deg: float, dip_deg: float) -> np.ndarray:
    """Upward unit normal of a plane given strike and dip.

    Right-hand rule: the plane dips towards ``strike_deg + 90`` (clockwise from north).
    """
    dip = np.deg2rad(dip_deg)
    dip_dir = np.deg2rad(strike_deg + 90.0)
    return np.array([np.sin(dip) * np.sin(dip_dir), np.sin(dip) * np.cos(dip_dir), np.cos(dip)])


def fracture_zone_mask(
    x_m: np.ndarray, y_m: np.ndarray, z_m: np.ndarray, zone: FractureZoneConfig
) -> np.ndarray:
    """Cells whose centre lies within half the zone thickness of the zone plane."""
    n = plane_normal(zone.strike_deg, zone.dip_deg)
    px, py, pz = zone.point_m
    distance = (x_m - px) * n[0] + (y_m - py) * n[1] + (z_m - pz) * n[2]
    return np.abs(distance) <= zone.thickness_m / 2.0


def void_mask(x_m: np.ndarray, y_m: np.ndarray, z_m: np.ndarray, void: VoidConfig) -> np.ndarray:
    """Cells whose centre lies inside the ellipsoid."""
    cx, cy, cz = void.center_m
    rx, ry, rz = void.radii_m
    return ((x_m - cx) / rx) ** 2 + ((y_m - cy) / ry) ** 2 + ((z_m - cz) / rz) ** 2 <= 1.0
