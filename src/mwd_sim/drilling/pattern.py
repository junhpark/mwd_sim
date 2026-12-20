"""Hole pattern generation and assignment to equipment configurations.

Angles follow docs/PHYSICS.md §1.1: ``theta_deg`` from vertical down, ``az_deg``
clockwise from north, coordinates east-north-up.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from mwd_sim.config import BenchGridPattern, FaceParallelPattern, GridConfig, HoleListPattern
from mwd_sim.conventions import tangent

_EDGE_TOL = 1e-9


@dataclass(frozen=True)
class Hole:
    """One drill hole. ``row``/``col`` index the pattern; ``order`` is the drilling
    order within the equipment configuration that drills it."""

    hole_id: str
    index: int
    row: int
    col: int
    collar_m: tuple[float, float, float]
    direction: tuple[float, float, float]
    length_m: float
    theta_deg: float
    az_deg: float
    config_id: str
    order: int

    @property
    def toe_m(self) -> tuple[float, float, float]:
        x, y, z = (
            c + self.length_m * d for c, d in zip(self.collar_m, self.direction, strict=True)
        )
        return x, y, z

    def points(self, depth_m: np.ndarray) -> np.ndarray:
        """Coordinates (n, 3) of points at the given depths along the hole axis."""
        return np.asarray(self.collar_m) + np.outer(depth_m, self.direction)


def assign_rigs(
    rows: np.ndarray, cols: np.ndarray, n_cols: int, rig_ids: list[str], assignment: str
) -> list[str]:
    """Rig id for each hole.

    - ``round_robin``: holes alternate between rigs in pattern order.
    - ``by_row``: each row goes to one rig, rows alternate between rigs.
    - ``by_block``: the columns are split into one contiguous block per rig.
    """
    n_rigs = len(rig_ids)
    if assignment == "round_robin":
        rig_index = np.arange(len(rows)) % n_rigs
    elif assignment == "by_row":
        rig_index = rows % n_rigs
    elif assignment == "by_block":
        rig_index = np.minimum(cols * n_rigs // n_cols, n_rigs - 1)
    else:
        raise ValueError(f"unknown assignment {assignment!r}")
    return [rig_ids[i] for i in rig_index]


def _grid_positions(
    pattern: BenchGridPattern | FaceParallelPattern,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Row index, column index, collar coordinates (n, 3) and column count, row by row."""
    if isinstance(pattern, BenchGridPattern):
        n_rows, n_cols = pattern.rows, pattern.cols
        rows, cols = (a.ravel() for a in np.indices((n_rows, n_cols)))
        x0, y0, z0 = pattern.first_collar_m
        shift = np.where(pattern.staggered & (rows % 2 == 1), pattern.spacing_m / 2.0, 0.0)
        collars = np.column_stack(
            [
                x0 + cols * pattern.spacing_m + shift,
                y0 + rows * pattern.burden_m,
                np.full(rows.shape, z0),
            ]
        )
        return rows, cols, collars, n_cols
    n_rows, n_cols = pattern.n_vertical, pattern.n_horizontal
    rows, cols = (a.ravel() for a in np.indices((n_rows, n_cols)))
    # Horizontal axis of the face: perpendicular to the drilling azimuth, +y for azimuth 90.
    azimuth = np.deg2rad(pattern.az_deg)
    across = np.array([-np.cos(azimuth), np.sin(azimuth), 0.0])
    across = np.where(np.abs(across) < 1e-15, 0.0, across)
    step_h = pattern.width_m / (n_cols - 1) if n_cols > 1 else 0.0
    step_v = pattern.height_m / (n_rows - 1) if n_rows > 1 else 0.0
    collars = (
        np.asarray(pattern.face_origin_m)
        + np.outer(cols * step_h, across)
        + np.outer(rows * step_v, [0.0, 0.0, 1.0])
    )
    return rows, cols, collars, n_cols


def _hole_list(pattern: HoleListPattern, config_ids: list[str]) -> list[Hole]:
    width = max(3, len(str(len(pattern.holes))))
    next_order = dict.fromkeys(config_ids, 0)
    holes: list[Hole] = []
    for i, spec in enumerate(pattern.holes):
        config_id = spec.config_id or config_ids[0]
        direction = tangent(spec.theta_deg, spec.az_deg)
        holes.append(
            Hole(
                hole_id=spec.hole_id or f"H{i + 1:0{width}d}",
                index=i,
                row=0,
                col=i,
                collar_m=spec.collar_m,
                direction=(float(direction[0]), float(direction[1]), float(direction[2])),
                length_m=spec.length_m,
                theta_deg=spec.theta_deg,
                az_deg=spec.az_deg,
                config_id=config_id,
                order=next_order[config_id],
            )
        )
        next_order[config_id] += 1
    ids = [hole.hole_id for hole in holes]
    if len(set(ids)) != len(ids):
        raise ValueError("pattern.holes: explicit and generated hole_id values collide")
    return holes


def generate_holes(
    pattern: BenchGridPattern | FaceParallelPattern | HoleListPattern, config_ids: list[str]
) -> list[Hole]:
    """All holes of a pattern in pattern order, with configuration and drilling order.

    - ``bench_grid``: rows along north (``burden_m`` apart), holes along east
      (``spacing_m`` apart); odd rows are shifted by half a spacing when ``staggered``.
    - ``face_parallel``: parallel holes spread evenly over the face rectangle,
      including its edges. Rows run upward, columns across the face.
    - ``hole_list``: the holes as listed, each with its own attitude.

    Each configuration drills its holes in pattern order.
    """
    if isinstance(pattern, HoleListPattern):
        return _hole_list(pattern, config_ids)
    rows, cols, collars, n_cols = _grid_positions(pattern)
    direction = tangent(pattern.theta_deg, pattern.az_deg)
    assigned = assign_rigs(rows, cols, n_cols, config_ids, pattern.assignment)
    width = max(3, len(str(len(rows))))
    next_order = dict.fromkeys(config_ids, 0)
    holes: list[Hole] = []
    for i, config_id in enumerate(assigned):
        holes.append(
            Hole(
                hole_id=f"H{i + 1:0{width}d}",
                index=i,
                row=int(rows[i]),
                col=int(cols[i]),
                collar_m=(float(collars[i, 0]), float(collars[i, 1]), float(collars[i, 2])),
                direction=(float(direction[0]), float(direction[1]), float(direction[2])),
                length_m=pattern.hole_length_m,
                theta_deg=pattern.theta_deg,
                az_deg=pattern.az_deg,
                config_id=config_id,
                order=next_order[config_id],
            )
        )
        next_order[config_id] += 1
    return holes


def check_holes_in_grid(holes: list[Hole], grid: GridConfig) -> None:
    """Raise ``ValueError`` if any hole leaves the rock grid."""
    lower = np.asarray(grid.origin_m)
    upper = lower + np.asarray(grid.size_m)
    for hole in holes:
        for label, point in (("collar", hole.collar_m), ("toe", hole.toe_m)):
            p = np.asarray(point)
            if np.any(p < lower - _EDGE_TOL) or np.any(p > upper + _EDGE_TOL):
                raise ValueError(
                    f"pattern: {label} of hole {hole.hole_id} at "
                    f"{tuple(round(float(v), 3) for v in p)} is outside the rock grid "
                    f"({tuple(lower.tolist())} to {tuple(upper.tolist())})"
                )
