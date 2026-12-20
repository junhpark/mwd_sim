"""Schema 1 scenarios run with ``simple_v0`` reproduce the Phase 1 penetration rates.

The files in tests/data/v0 were written by the Phase 1 engine (tag: merge of PR 1)
before the Phase 2 changes: the noise-free penetration rate of every interval for a
subset of holes, and its mean for every hole.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mwd_sim.config import load_scenario

from .conftest import V0_SCENARIO_DIR, phase1_interval_pr

GOLDEN_DIR = Path(__file__).parent / "data" / "v0"


@pytest.mark.parametrize("name", ["bench_rotary", "drift_percussive"])
def test_schema_1_scenarios_give_the_phase_1_penetration_rate(name: str) -> None:
    cfg = load_scenario(V0_SCENARIO_DIR / f"{name}.yaml")
    assert cfg.interaction.model == "simple_v0"
    pr = phase1_interval_pr(cfg)

    golden = pd.read_csv(GOLDEN_DIR / f"{name}_pr.csv")
    merged = golden.merge(pr, on=["hole_id", "depth_m"], how="left", validate="one_to_one")
    assert len(merged) == len(golden) > 1000
    assert not merged["pr_m_per_min"].isna().any()
    assert merged["pr_m_per_min"].to_numpy() == pytest.approx(
        merged["pr_true_m_per_min"].to_numpy(), rel=1e-7
    )

    hole_mean = pd.read_csv(GOLDEN_DIR / f"{name}_hole_mean.csv")
    ours = pr.groupby("hole_id", sort=True)["pr_m_per_min"].mean()
    assert ours.index.tolist() == hole_mean["hole_id"].tolist()
    assert np.allclose(ours.to_numpy(), hole_mean["pr_true_m_per_min"].to_numpy(), rtol=1e-7)
