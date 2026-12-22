"""Finite joint planes and thin layers placed analytically (docs/PHYSICS.md §10, eqs.
G3 and G4; docs/PHASE3.md, work item 9).

Structures thinner than the rock grid are not written into the grid. A joint is a disc
(centre, normal, radius) with an aperture; a thin layer is an unbounded plane with a
thickness. Their crossings with a hole are found from the geometry, so that position
and length along the hole do not depend on the grid or on the step of the engine.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import inf
from typing import Any

import numpy as np
import pandas as pd

from mwd_sim.geology.features import plane_normal

# Below this |N·t| the hole runs along the plane: no crossing is recorded.
PARALLEL_TOL = 1.0e-6

OPEN, FILLED, TIGHT, THIN_LAYER = "open", "filled", "tight", "thin_layer"


@dataclass(frozen=True)
class Plane:
    """A joint (``kind`` ``joint``) or a thin layer (``thin_layer``)."""

    joint_id: str
    kind: str
    center_m: tuple[float, float, float]
    normal: tuple[float, float, float]  # unit vector, ENU
    radius_m: float  # inf for a thin layer
    thickness_m: float  # aperture of a joint or thickness of a layer, along the normal
    filling: str | None = None
    strength_factor: float = 1.0
    unit: str | None = None

    @property
    def effect(self) -> str:
        """What the plane does to a hole that crosses it."""
        if self.kind == THIN_LAYER:
            return THIN_LAYER
        if self.thickness_m <= 0.0:
            return TIGHT
        return OPEN if self.filling is None else FILLED


@dataclass(frozen=True)
class Crossing:
    """One crossing of a hole with a plane."""

    plane: Plane
    md_m: float  # where the hole axis meets the mid-plane
    md_start_m: float
    md_end_m: float
    cos_angle: float  # |N·t|

    @property
    def length_m(self) -> float:
        """Apparent length inside the hole."""
        return self.md_end_m - self.md_start_m


def crossing_distance_m(
    normal: Sequence[float],
    point: Sequence[float],
    start: Sequence[float],
    tangent: Sequence[float],
) -> float | None:
    """Eq. G3: distance ``s = N·(p − q) / (N·t)`` from ``start`` along the unit vector
    ``tangent`` to the plane through ``point``. None if the line runs along the plane
    (parallel to it or inside it)."""
    n_t = normal[0] * tangent[0] + normal[1] * tangent[1] + normal[2] * tangent[2]
    if abs(n_t) < PARALLEL_TOL:
        return None
    n_pq = (
        normal[0] * (point[0] - start[0])
        + normal[1] * (point[1] - start[1])
        + normal[2] * (point[2] - start[2])
    )
    return n_pq / n_t


def apparent_length_m(
    thickness_m: float, normal: Sequence[float], tangent: Sequence[float]
) -> float:
    """Eq. G4: a layer or opening of normal thickness ``b`` is seen over ``b / |N·t|``
    along the hole."""
    n_t = abs(normal[0] * tangent[0] + normal[1] * tangent[1] + normal[2] * tangent[2])
    if n_t < PARALLEL_TOL:
        raise ValueError("the hole runs along the plane: no apparent length")
    return thickness_m / n_t


def planes_from_config(features: Sequence[Any]) -> list[Plane]:
    """Planes of the ``joint`` and ``thin_layer`` features of a scenario, with ids
    ``J001``, ``J002``, ... in the order of the scenario."""
    planes: list[Plane] = []
    for feature in features:
        kind = getattr(feature, "type", None)
        if kind not in ("joint", THIN_LAYER):
            continue
        joint_id = f"J{len(planes) + 1:03d}"
        normal = tuple(float(v) for v in plane_normal(feature.strike_deg, feature.dip_deg))
        if kind == "joint":
            planes.append(
                Plane(
                    joint_id,
                    kind,
                    tuple(feature.center_m),
                    normal,  # type: ignore[arg-type]
                    feature.radius_m,
                    feature.aperture_m,
                    feature.filling,
                    feature.strength_factor,
                )
            )
        else:
            planes.append(
                Plane(
                    joint_id,
                    kind,
                    tuple(feature.point_m),
                    normal,  # type: ignore[arg-type]
                    inf,
                    feature.thickness_m,
                    unit=feature.unit,
                )
            )
    return planes


def hole_crossings(
    planes: Sequence[Plane], path_md_m: np.ndarray, path_xyz_m: np.ndarray
) -> list[Crossing]:
    """Crossings of a hole with the planes, by depth.

    The hole is a chain of straight segments between the stations ``path_xyz_m`` at
    the depths ``path_md_m`` (two stations for a straight hole). A crossing is recorded
    where a segment meets the mid-plane inside the radius of the plane (eq. G3); its
    interval is the apparent length (eq. G4) centred there, cut at the ends of the hole.
    """
    md = np.asarray(path_md_m, dtype=float)
    xyz = np.asarray(path_xyz_m, dtype=float)
    total = float(md[-1])
    found: list[Crossing] = []
    last = len(md) - 2
    for plane in planes:
        center = np.asarray(plane.center_m)
        for i in range(len(md) - 1):
            step = xyz[i + 1] - xyz[i]
            chord = float(np.linalg.norm(step))
            if chord <= 0.0:
                continue
            tangent = step / chord
            s = crossing_distance_m(plane.normal, plane.center_m, xyz[i], tangent)
            if s is None or s < 0.0 or s > chord or (s == chord and i != last):
                continue
            where = xyz[i] + s * tangent
            if float(np.linalg.norm(where - center)) > plane.radius_m:
                continue
            cos_angle = abs(float(np.dot(plane.normal, tangent)))
            at = float(md[i]) + s * (float(md[i + 1]) - float(md[i])) / chord
            half = 0.5 * plane.thickness_m / cos_angle
            found.append(Crossing(plane, at, max(0.0, at - half), min(total, at + half), cos_angle))
    return sorted(found, key=lambda crossing: crossing.md_start_m)


def joints_table(planes: Sequence[Plane]) -> pd.DataFrame:
    """``truth/joints.csv`` (docs/DATA_CONTRACT.md §4)."""
    return pd.DataFrame(
        [
            {
                "joint_id": plane.joint_id,
                "kind": plane.kind,
                "center_e_m": plane.center_m[0],
                "center_n_m": plane.center_m[1],
                "center_u_m": plane.center_m[2],
                "normal_e": plane.normal[0],
                "normal_n": plane.normal[1],
                "normal_u": plane.normal[2],
                "radius_m": None if plane.radius_m == inf else plane.radius_m,
                "thickness_m": plane.thickness_m,
                "filling": plane.filling,
                "unit_name": plane.unit,
            }
            for plane in planes
        ]
    )
