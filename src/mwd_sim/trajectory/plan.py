"""Planned trajectories: straight holes along the planned attitude (eq. T1), and the
true and measured paths that a scenario adds to them (docs/PHYSICS.md §12)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import numpy as np
import pandas as pd

from mwd_sim.config import DeviationConfig, MeasuredSurveyConfig
from mwd_sim.drilling.pattern import Hole
from mwd_sim.trajectory.deviation import measured_trajectory, survey_rows, true_trajectory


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


def with_paths(
    holes: list[Hole],
    deviation: DeviationConfig,
    measured: MeasuredSurveyConfig,
    deviation_rng: Callable[[int], np.random.Generator],
    survey_rng: Callable[[int], np.random.Generator],
) -> list[Hole]:
    """The holes with their true path (deviation on) and their measured survey
    (survey on). ``deviation_rng(hole_index)`` and ``survey_rng(hole_index)`` give the
    random streams of one hole. With both off the holes come back unchanged."""
    if not (deviation.enabled or measured.enabled):
        return holes
    out = []
    for hole in holes:
        true_path = (
            true_trajectory(hole, deviation, deviation_rng(hole.index))
            if deviation.enabled
            else None
        )
        log_path = (
            measured_trajectory(hole, true_path, measured, survey_rng(hole.index))
            if measured.enabled
            else None
        )
        out.append(replace(hole, true_path=true_path, log_path=log_path))
    return out


def measured_survey(holes: list[Hole], sigma_deg: float) -> pd.DataFrame:
    """``survey`` rows of version ``measured`` for the holes that were surveyed."""
    frames = [
        survey_rows(hole.hole_id, hole.log_path, "measured", sigma_deg)
        for hole in holes
        if hole.log_path is not None
    ]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def true_survey(holes: list[Hole]) -> pd.DataFrame:
    """``survey_truth`` rows: the stations of the true paths."""
    frames = [
        survey_rows(hole.hole_id, hole.true_path) for hole in holes if hole.true_path is not None
    ]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
