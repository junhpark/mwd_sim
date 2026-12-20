"""Shared fixtures."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

SCENARIO_DIR = Path(__file__).resolve().parents[1] / "scenarios"
SCENARIO_FILES = ("bench_rotary.yaml", "drift_percussive.yaml")


def load_raw(name: str) -> dict[str, Any]:
    return yaml.safe_load((SCENARIO_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture
def bench_raw() -> dict[str, Any]:
    return copy.deepcopy(load_raw("bench_rotary.yaml"))


@pytest.fixture
def drift_raw() -> dict[str, Any]:
    return copy.deepcopy(load_raw("drift_percussive.yaml"))
