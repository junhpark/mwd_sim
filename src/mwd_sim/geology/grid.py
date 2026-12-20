"""RockGrid: cell arrays of rock properties and point sampling (docs/v0/PHYSICS.md §2.1, §2.5)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

_EDGE_TOL = 1e-9
_AXES = {"x": 0, "y": 1, "z": 2}


@dataclass(frozen=True)
class RockSamples:
    """Rock properties sampled along one hole (arrays of length n)."""

    md_m: np.ndarray
    unit_id: np.ndarray
    ucs_pa: np.ndarray
    abrasivity: np.ndarray
    fracture_index: np.ndarray
    is_void: np.ndarray

    def __len__(self) -> int:
        return len(self.md_m)

    def subset(self, index: np.ndarray) -> RockSamples:
        """The samples selected by a boolean mask or an index array."""
        return RockSamples(
            md_m=self.md_m[index],
            unit_id=self.unit_id[index],
            ucs_pa=self.ucs_pa[index],
            abrasivity=self.abrasivity[index],
            fracture_index=self.fracture_index[index],
            is_void=self.is_void[index],
        )


@dataclass(frozen=True)
class RockGrid:
    """Regular grid of rock properties. Arrays are indexed ``[ix, iy, iz]``, z upward.

    Void cells keep the strength and abrasivity of the surrounding rock and are
    marked only by ``is_void``.
    """

    origin_m: tuple[float, float, float]
    cell_m: tuple[float, float, float]
    unit_names: tuple[str, ...]
    unit_id: np.ndarray
    ucs_pa: np.ndarray
    abrasivity: np.ndarray
    fracture_index: np.ndarray
    is_void: np.ndarray

    @property
    def shape(self) -> tuple[int, int, int]:
        return self.unit_id.shape  # type: ignore[return-value]

    @property
    def size_m(self) -> tuple[float, float, float]:
        sx, sy, sz = (n * c for n, c in zip(self.shape, self.cell_m, strict=True))
        return sx, sy, sz

    def centers(self, axis: str) -> np.ndarray:
        """Cell-centre coordinates along one axis ("x", "y" or "z")."""
        i = _AXES[axis]
        return self.origin_m[i] + (np.arange(self.shape[i]) + 0.5) * self.cell_m[i]

    def cell_index(self, points_xyz: np.ndarray) -> np.ndarray:
        """Integer cell index (n, 3) of each point; raises if a point is outside the grid."""
        points = np.atleast_2d(np.asarray(points_xyz, dtype=float))
        if points.shape[1] != 3:
            raise ValueError("points_xyz must have shape (n, 3)")
        rel = (points - np.asarray(self.origin_m)) / np.asarray(self.cell_m)
        shape = np.asarray(self.shape)
        outside = np.any((rel < -_EDGE_TOL) | (rel > shape + _EDGE_TOL), axis=1)
        if outside.any():
            first = points[np.argmax(outside)]
            upper = np.asarray(self.origin_m) + np.asarray(self.size_m)
            raise ValueError(
                f"{int(outside.sum())} of {len(points)} sample points are outside the rock grid "
                f"(first: {tuple(float(v) for v in first)}; grid spans {self.origin_m} to "
                f"{tuple(float(v) for v in upper)})"
            )
        return np.clip(np.floor(rel).astype(int), 0, shape - 1)

    def sample(self, points_xyz: np.ndarray, md_m: np.ndarray | None = None) -> RockSamples:
        """Read the properties of the cell containing each point (nearest cell).

        ``md_m`` defaults to the distance from the first point.
        """
        points = np.atleast_2d(np.asarray(points_xyz, dtype=float))
        ix, iy, iz = self.cell_index(points).T
        if md_m is None:
            md_m = np.linalg.norm(points - points[0], axis=1)
        return RockSamples(
            md_m=np.asarray(md_m, dtype=float),
            unit_id=self.unit_id[ix, iy, iz],
            ucs_pa=self.ucs_pa[ix, iy, iz],
            abrasivity=self.abrasivity[ix, iy, iz],
            fracture_index=self.fracture_index[ix, iy, iz],
            is_void=self.is_void[ix, iy, iz],
        )

    def section(self, axis: str, position_m: float) -> dict[str, np.ndarray]:
        """Axis-aligned slice through the grid at ``axis = position_m``.

        Returns the 2D property arrays plus the cell-centre coordinates of the two
        remaining axes (keys ``x_m``/``y_m``/``z_m``). Arrays are indexed in the
        order of the remaining axes, e.g. ``[ix, iz]`` for ``axis="y"``.
        """
        if axis not in _AXES:
            raise ValueError(f"axis must be one of {sorted(_AXES)}, got {axis!r}")
        i = _AXES[axis]
        rel = (position_m - self.origin_m[i]) / self.cell_m[i]
        if rel < -_EDGE_TOL or rel > self.shape[i] + _EDGE_TOL:
            raise ValueError(f"section position {axis}={position_m} is outside the rock grid")
        index = int(np.clip(np.floor(rel), 0, self.shape[i] - 1))
        out: dict[str, np.ndarray] = {
            f"{name}_m": self.centers(name) for name in _AXES if name != axis
        }
        for key in ("unit_id", "ucs_pa", "abrasivity", "fracture_index", "is_void"):
            out[key] = np.take(getattr(self, key), index, axis=i)
        return out
