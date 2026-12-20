"""Planned trajectories: straight holes along the planned attitude (eq. T1)."""

from __future__ import annotations

import pandas as pd

from mwd_sim.drilling.pattern import Hole


def plan_survey(holes: list[Hole]) -> pd.DataFrame:
    """``survey`` rows of the plan: the collar and the toe of each straight hole.

    The plan has no measurement uncertainty: ``sigma_deg`` stays blank.
    """
    rows = []
    for hole in holes:
        for md, point in ((0.0, hole.collar_m), (hole.length_m, hole.toe_m)):
            rows.append(
                {
                    "hole_id": hole.hole_id,
                    "version": "plan",
                    "md_m": md,
                    "theta_deg": hole.theta_deg,
                    "az_deg": hole.az_deg,
                    "e_m": point[0],
                    "n_m": point[1],
                    "u_m": point[2],
                    "sigma_deg": float("nan"),
                }
            )
    return pd.DataFrame(rows)
