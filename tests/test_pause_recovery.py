"""The bit after a pause (docs/PHASE4.md, work item 1): while the feed comes back the
cylinder holds its place, so the depth sensor does not run backwards and the logger
sees no depth jump (docs/PHYSICS.md §2, below eq. A6)."""

from __future__ import annotations

from functools import cache
from typing import Any

import numpy as np
import pytest
import yaml

from mwd_sim.config import Scenario
from mwd_sim.engine import RunResult, run_scenario

from .conftest import SCENARIO_DIR

DEPTH_BIT = 2
PAUSES = ("stop", "flush_only", "rod_change")


def raw_hole(pause: str, percussion_factor: float) -> dict[str, Any]:
    """One horizontal top-hammer hole of 2 m of the drift example with a pause of 10 s
    at 1.0 m."""
    text = (SCENARIO_DIR / "drift_percussive_time.yaml").read_text(encoding="utf-8")
    raw = yaml.safe_load(text)
    raw["pattern"].update(n_horizontal=1, n_vertical=1, hole_length_m=2.0)
    raw["output"] = {"plots": False}
    control = raw["equipment"][0]["control"]
    control["percussion_pressure_bar"] *= percussion_factor
    if pause == "rod_change":
        raw["equipment"][0]["string"] = {"rod_length_m": 1.0}
        raw["effects"]["rod_change"] = {"enabled": True, "time_s": 10.0}
    else:
        raw["operation"] = {
            "actions": [{"type": pause, "config_id": "J1-B1", "at_md_m": 1.0, "duration_s": 10.0}]
        }
    return raw


@cache
def paused(pause: str, percussion_factor: float) -> RunResult:
    return run_scenario(Scenario.model_validate(raw_hole(pause, percussion_factor)))


@pytest.mark.parametrize("percussion_factor", [1.0, 0.7])
@pytest.mark.parametrize("pause", PAUSES)
def test_the_depth_sensor_does_not_run_backwards_after_a_pause(
    pause: str, percussion_factor: float
) -> None:
    result = paused(pause, percussion_factor)
    sample = result.log["sample"]
    (rig,) = result.rig_configs
    resolution = rig.sensors["md_m"].resolution
    drilling = sample[sample["state"].isin(["COLLAR", "DRILL", "LIMIT"])]
    back = -np.diff(drilling["md_m"].to_numpy())
    assert back.max() <= 2.0 * resolution
    # The pause is there: the bottom stood still for its ten seconds.
    events = result.log["event"]
    kind = "rod_change" if pause == "rod_change" else pause
    (row,) = events[events["type"] == kind].itertuples(index=False)
    assert row.t_end_s - row.t_start_s == pytest.approx(10.0, abs=0.2)
    assert row.md_start_m == pytest.approx(1.0, abs=0.01)


@pytest.mark.parametrize("percussion_factor", [1.0, 0.7])
@pytest.mark.parametrize("pause", PAUSES)
def test_no_depth_jump_without_an_injection(pause: str, percussion_factor: float) -> None:
    result = paused(pause, percussion_factor)
    assert "depth_jump" not in set(result.log["event"]["type"])
    sample = result.log["sample"]
    assert (sample["quality"].to_numpy() & DEPTH_BIT == 0).all()
    assert (result.interval["quality"].to_numpy() & DEPTH_BIT == 0).all()
    last = sample.iloc[-1]
    assert last["bottom_m"] == pytest.approx(last["md_m"], abs=1e-9)
    assert last["bottom_m"] == pytest.approx(2.0, abs=1e-3)


def test_the_true_bit_never_moves_back_while_the_feed_drives() -> None:
    result = paused("stop", 0.7)
    truth = result.truth["sample_truth"]
    driving = truth[truth["state_true"].isin(["COLLAR", "DRILL", "LIMIT"])]
    assert (np.diff(driving["x_bit_m"].to_numpy()) >= -1e-9).all()
    assert (np.diff(truth["h_bottom_m"].to_numpy()) >= 0.0).all()
