"""Whole-run module shared by both engines (docs/PHASE3.md, work item 1)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from mwd_sim.config import Scenario
from mwd_sim.contract.writer import write_run
from mwd_sim.engine import quasi_static, run, run_scenario

from .conftest import kit_raw, uniform_raw


def test_entry_points_are_the_same_function() -> None:
    assert quasi_static.run_scenario is run.run_scenario is run_scenario
    assert quasi_static.RunResult is run.RunResult
    assert quasi_static.ConfigState is run.ConfigState


def test_manifest_names_the_engine(tmp_path: Path) -> None:
    result = run_scenario(Scenario.model_validate(kit_raw()))
    paths = write_run(result, tmp_path)
    manifest = json.loads(paths["manifest"].read_text(encoding="utf-8"))
    assert manifest["engine"] == "quasi_static"


def test_time_domain_needs_kit_v1() -> None:
    raw: dict[str, Any] = uniform_raw()  # schema 1: converted with interaction.model simple_v0
    cfg = Scenario.model_validate(raw).to_dict()
    cfg["engine"]["kind"] = "time_domain"
    with pytest.raises(ValidationError, match=r"engine\.kind.*interaction\.model 'simple_v0'"):
        Scenario.model_validate(cfg)


def test_control_period_is_a_multiple_of_the_step() -> None:
    with pytest.raises(ValidationError, match="control_dt_s"):
        Scenario.model_validate(kit_raw(engine={"dt_s": 0.005, "control_dt_s": 0.012}))
