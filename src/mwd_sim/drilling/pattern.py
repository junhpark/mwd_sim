"""Hole pattern generation and rig assignment (docs/v0/PHASE1.md T4)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from mwd_sim.config import BenchGridPattern, FaceParallelPattern, GridConfig

_EDGE_TOL = 1e-9


@dataclass(frozen=True)
class Hole:
    """One drill hole. ``row``/``col`` index the pattern; ``order`` is the drilling
    order within the rig that drills it."""

    hole_id: str
    index: int
    row: int
    col: int
    collar_m: tuple[float, float, float]
    direction: tuple[float, float, float]
    length_m: float
    dip_deg: float
    azimuth_deg: float
    rig_id: str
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


def direction_vector(dip_deg: float, azimuth_deg: float) -> np.ndarray:
    """Unit vector of a hole. Dip is measured downward from horizontal (90 = vertical
    down), azimuth clockwise from north (+y)."""
    dip, azimuth = np.deg2rad(dip_deg), np.deg2rad(azimuth_deg)
    vector = np.array([np.cos(dip) * np.sin(azimuth), np.cos(dip) * np.cos(azimuth), -np.sin(dip)])
    return np.where(np.abs(vector) < 1e-15, 0.0, vector)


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
    azimuth = np.deg2rad(pattern.azimuth_deg)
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


def generate_holes(
    pattern: BenchGridPattern | FaceParallelPattern, rig_ids: list[str]
) -> list[Hole]:
    """All holes of a pattern in pattern order (row by row), with rig and drilling order.

    - ``bench_grid``: rows along y (``burden_m`` apart), holes along x (``spacing_m``
      apart); odd rows are shifted by half a spacing when ``staggered``.
    - ``face_parallel``: parallel holes spread evenly over the face rectangle,
      including its edges. Rows run upward, columns across the face.

    Each rig drills its holes in pattern order.
    """
    rows, cols, collars, n_cols = _grid_positions(pattern)
    direction = direction_vector(pattern.dip_deg, pattern.azimuth_deg)
    rigs = assign_rigs(rows, cols, n_cols, rig_ids, pattern.assignment)
    width = max(3, len(str(len(rows))))
    next_order = dict.fromkeys(rig_ids, 0)
    holes: list[Hole] = []
    for i, rig_id in enumerate(rigs):
        holes.append(
            Hole(
                hole_id=f"H{i + 1:0{width}d}",
                index=i,
                row=int(rows[i]),
                col=int(cols[i]),
                collar_m=(float(collars[i, 0]), float(collars[i, 1]), float(collars[i, 2])),
                direction=(float(direction[0]), float(direction[1]), float(direction[2])),
                length_m=pattern.hole_length_m,
                dip_deg=pattern.dip_deg,
                azimuth_deg=pattern.azimuth_deg,
                rig_id=rig_id,
                order=next_order[rig_id],
            )
        )
        next_order[rig_id] += 1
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
