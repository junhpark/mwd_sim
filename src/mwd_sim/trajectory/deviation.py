"""True trajectories with deviation and measured surveys (docs/PHYSICS.md §12).

The true path of a hole leaves the plan by a direction error at the collar and a gentle
bend that grows with depth. A measured survey reads the true direction at stations with
an angular error and places them by minimum curvature (eq. T2).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from mwd_sim.trajectory.curvature import Trajectory, angles_deg

if TYPE_CHECKING:
    from mwd_sim.config import DeviationConfig, MeasuredSurveyConfig
    from mwd_sim.drilling.pattern import Hole

_VERTICAL_TOL = 1.0e-9


def perpendicular_basis(direction: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Two unit vectors across a direction: the first horizontal (east for a vertical
    direction), the second completing the right-handed set ``(e1, e2, direction)``."""
    d = np.asarray(direction, dtype=float)
    e1 = np.cross([0.0, 0.0, 1.0], d)
    norm = float(np.linalg.norm(e1))
    e1 = np.array([1.0, 0.0, 0.0]) if norm < _VERTICAL_TOL else e1 / norm
    return e1, np.cross(d, e1)


def rotate(direction: np.ndarray, across_rad: np.ndarray) -> np.ndarray:
    """Unit vectors (n, 3): ``direction`` turned by the angles ``across_rad`` (n, 2)
    towards the two vectors of its perpendicular basis."""
    d = np.asarray(direction, dtype=float)
    a = np.atleast_2d(np.asarray(across_rad, dtype=float))
    if d.ndim == 1:
        e1, e2 = perpendicular_basis(d)
        side = a[:, :1] * e1 + a[:, 1:] * e2
    else:
        bases = [perpendicular_basis(row) for row in d]
        side = a[:, :1] * np.array([b[0] for b in bases]) + a[:, 1:] * np.array(
            [b[1] for b in bases]
        )
    angle = np.linalg.norm(a, axis=1, keepdims=True)
    # sin(x)/x, 1 at x = 0 (np.sinc is sin(pi x)/(pi x)).
    return np.cos(angle) * d + np.sinc(angle / np.pi) * side


def stations(length_m: float, station_m: float) -> np.ndarray:
    """Station depths from the collar to the toe, ``station_m`` apart; the toe is
    always a station."""
    n = max(1, int(np.ceil(length_m / station_m - 1e-9)))
    md = np.minimum(np.arange(n + 1) * station_m, length_m)
    md[-1] = length_m
    return md


def true_trajectory(hole: Hole, cfg: DeviationConfig, rng: np.random.Generator) -> Trajectory:
    """True path of a hole: the plan direction turned by a collar error (two normal
    angles across the hole) plus a bend at a constant rate (two normal rates)."""
    sigma = np.deg2rad(cfg.collar_sigma_deg)
    rate = np.deg2rad(cfg.bend_sigma_deg_per_m)
    collar_error = rng.normal(0.0, 1.0, 2) * sigma
    bend = rng.normal(0.0, 1.0, 2) * rate
    md = stations(hole.length_m, cfg.station_m)
    tangent = rotate(np.asarray(hole.direction), collar_error + md[:, None] * bend)
    return Trajectory.from_stations(hole.collar_m, md, tangent)


def measured_trajectory(
    hole: Hole, true_path: Trajectory | None, cfg: MeasuredSurveyConfig, rng: np.random.Generator
) -> Trajectory:
    """Survey of a hole: the true direction at stations ``station_m`` apart, each read
    with a normal error of ``sigma_deg`` across the hole, placed from the collar by
    minimum curvature."""
    md = stations(hole.length_m, cfg.station_m)
    if true_path is None:
        true = np.tile(np.asarray(hole.direction, dtype=float), (len(md), 1))
    else:
        true = true_path.tangent_at(md)
    error = rng.normal(0.0, 1.0, (len(md), 2)) * np.deg2rad(cfg.sigma_deg)
    return Trajectory.from_stations(hole.collar_m, md, rotate(true, error))


def survey_rows(
    hole_id: str, path: Trajectory, version: str | None = None, sigma_deg: float = float("nan")
) -> pd.DataFrame:
    """Rows of the ``survey`` table (or of ``survey_truth`` without ``version``)."""
    theta, az = angles_deg(path.tangent)
    frame = pd.DataFrame(
        {
            "hole_id": hole_id,
            "md_m": path.md_m,
            "theta_deg": theta,
            "az_deg": az,
            "e_m": path.xyz_m[:, 0],
            "n_m": path.xyz_m[:, 1],
            "u_m": path.xyz_m[:, 2],
            "sigma_deg": sigma_deg,
        }
    )
    if version is not None:
        frame.insert(1, "version", version)
    return frame
