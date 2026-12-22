"""Synthetic independent test values drawn from the rock field (docs/DATA_CONTRACT.md §3.8).

A label is what a laboratory or field test on a specimen would give: the mean of the
true property over the specimen length, with a measurement error. Specimens are not
recovered where the rock is too fractured or missing, which reproduces the selection
bias of real test data. Labels are measured data: they go to ``log/label.csv``.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

from mwd_sim import units
from mwd_sim.config import LabelSpec
from mwd_sim.drilling.pattern import Hole
from mwd_sim.geology.grid import RockGrid

# Assumption: point load index Is50 = UCS / 24 (a common conversion factor; site
# calibrations differ). Used only to give synthetic point-load labels a plausible scale.
POINT_LOAD_UCS_RATIO = 24.0


def make_labels(
    specs: list[LabelSpec],
    holes: list[Hole],
    grid: RockGrid,
    dz_m: float,
    rng_for: Callable[..., np.random.Generator],
) -> pd.DataFrame:
    """``label`` rows for every label specification.

    ``rng_for(spec_index, hole_index)`` returns the random stream of one hole, so the
    labels of a hole do not depend on the other holes.
    """
    rows = []
    for s, spec in enumerate(specs):
        half = spec.specimen_length_m / 2.0
        for hole in holes[:: spec.hole_every]:
            rng = rng_for(s, hole.index)
            centres = np.arange(spec.spacing_m / 2.0, hole.length_m - half, spec.spacing_m)
            errors = np.exp(spec.error_cv * rng.standard_normal(len(centres)))
            for j, (centre, error) in enumerate(zip(centres, errors, strict=True)):
                n_points = max(2, round(spec.specimen_length_m / dz_m) + 1)
                md = np.linspace(centre - half, centre + half, n_points)
                rock = grid.sample(hole.rock_points(md), md)
                if rock.is_void.any() or rock.fracture_index.mean() > (
                    spec.no_recovery_fracture_index
                ):
                    continue  # no core recovered
                ucs_mpa = float(units.pa_to_mpa(rock.ucs_pa.mean()))
                value = ucs_mpa if spec.method == "ucs_lab" else ucs_mpa / POINT_LOAD_UCS_RATIO
                value *= float(error)
                e, n_, u = hole.log_points(np.array([centre]))[0]
                rows.append(
                    {
                        "label_id": f"L{s + 1}-{hole.hole_id}-{j + 1:03d}",
                        "hole_id": hole.hole_id,
                        "method": spec.method,
                        "from_md_m": centre - half,
                        "to_md_m": centre + half,
                        "e_m": e,
                        "n_m": n_,
                        "u_m": u,
                        "value": value,
                        "unit": "MPa",
                        "sigma": spec.error_cv * value,
                        "orientation": "axial",
                        "match_basis": "md",
                    }
                )
    return pd.DataFrame(rows)
