"""Smoke tests for the repository scaffold. Phase 1 adds the real test suite."""

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

import mwd_sim
from mwd_sim.cli import app

SCENARIO_DIR = Path(__file__).resolve().parents[1] / "scenarios"
REQUIRED_KEYS = {"name", "seed", "geology", "rigs", "pattern", "effects", "logging", "output"}


def test_version_string() -> None:
    assert isinstance(mwd_sim.__version__, str)


def test_cli_version() -> None:
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert mwd_sim.__version__ in result.output


@pytest.mark.parametrize("name", ["bench_rotary.yaml", "drift_percussive.yaml"])
def test_example_scenarios_are_well_formed(name: str) -> None:
    data = yaml.safe_load((SCENARIO_DIR / name).read_text(encoding="utf-8"))
    assert REQUIRED_KEYS <= data.keys()
    assert {rig["kind"] for rig in data["rigs"]} <= {"rotary", "percussive"}
