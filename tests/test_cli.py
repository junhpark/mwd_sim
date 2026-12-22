from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

import mwd_sim
from mwd_sim.cli import app

from .conftest import SCENARIO_DIR, SCENARIO_FILES, V0_SCENARIO_DIR, kit_raw

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert mwd_sim.__version__ in result.output


@pytest.mark.parametrize("name", SCENARIO_FILES)
def test_run_example_scenarios(name: str, tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = runner.invoke(app, ["run", str(SCENARIO_DIR / name), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert "intervals" in result.output and "log/interval.csv" in result.output
    for file in (
        "log/interval.csv",
        "log/hole.csv",
        "log/rig_config.csv",
        "truth/interval_truth.csv",
        "truth/geology.npz",
        "scenario.yaml",
        "manifest.json",
    ):
        assert (out / file).is_file()
    assert (out / "plots" / "section.png").is_file()
    assert (out / "plots" / "plan.png").is_file()
    assert len(list((out / "plots").glob("hole_*.png"))) == 6
    log = pd.read_csv(out / "log" / "interval.csv")
    assert len(log) == len(pd.read_csv(out / "truth" / "interval_truth.csv")) > 5000


def test_run_twice_gives_identical_logs_and_seed_override_changes_them(tmp_path: Path) -> None:
    scenario = str(SCENARIO_DIR / "drift_percussive.yaml")
    for name, extra in (("a", []), ("b", []), ("c", ["--seed", "8"])):
        args = ["run", scenario, "--out", str(tmp_path / name), "--no-plots", *extra]
        assert runner.invoke(app, args).exit_code == 0
    log = Path("log") / "interval.csv"
    assert (tmp_path / "a" / log).read_bytes() == (tmp_path / "b" / log).read_bytes()
    assert (tmp_path / "a" / log).read_bytes() != (tmp_path / "c" / log).read_bytes()
    assert not (tmp_path / "a" / "plots").exists()
    written = yaml.safe_load((tmp_path / "c" / "scenario.yaml").read_text())
    assert written["seeds"] == {"geology": 8, "operation": 8, "sensor": 8}


def test_run_kit_v1_scenario(tmp_path: Path) -> None:
    raw = kit_raw()
    path = tmp_path / "kit.yaml"
    path.write_text(yaml.safe_dump(raw))
    out = tmp_path / "o"
    result = runner.invoke(app, ["run", str(path), "--out", str(out), "--no-plots"])
    assert result.exit_code == 0, result.output
    assert (out / "log" / "interval.csv").is_file()
    assert (out / "truth" / "interval_truth.csv").is_file()


@pytest.mark.parametrize("directory", [SCENARIO_DIR, V0_SCENARIO_DIR], ids=["v2", "v0"])
@pytest.mark.parametrize("name", SCENARIO_FILES)
def test_validate_example_scenarios(name: str, directory: Path) -> None:
    result = runner.invoke(app, ["validate", str(directory / name)])
    assert result.exit_code == 0
    assert result.output.startswith("OK ")


@pytest.mark.parametrize("name", SCENARIO_FILES)
def test_run_schema_1_scenarios(name: str, tmp_path: Path) -> None:
    out = tmp_path / "out"
    args = ["run", str(V0_SCENARIO_DIR / name), "--out", str(out), "--no-plots"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    written = yaml.safe_load((out / "scenario.yaml").read_text())
    assert written["schema_version"] == 2
    assert written["interaction"]["model"] == "simple_v0"
    assert runner.invoke(app, ["check", str(out / "log")]).exit_code == 0


def test_validate_reports_the_invalid_field(bench_raw: dict[str, Any], tmp_path: Path) -> None:
    bench_raw["geology"]["units"]["soft"]["ucs_mean_mpa"] = -1
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(bench_raw))
    result = runner.invoke(app, ["validate", str(bad)])
    assert result.exit_code == 1
    assert "geology.units.soft.ucs_mean_mpa" in result.output


def test_validate_reports_holes_outside_the_grid(bench_raw: dict[str, Any], tmp_path: Path) -> None:
    bench_raw["pattern"]["hole_length_m"] = 20
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(bench_raw))
    for command in (["validate", str(bad)], ["run", str(bad), "--out", str(tmp_path / "o")]):
        result = runner.invoke(app, command)
        assert result.exit_code == 1
        assert "outside the rock grid" in result.output
    assert not (tmp_path / "o").exists()


def test_missing_scenario_file() -> None:
    result = runner.invoke(app, ["validate", "does_not_exist.yaml"])
    assert result.exit_code != 0


def test_presets_lists_example_scenarios(tmp_path: Path) -> None:
    result = runner.invoke(app, ["presets"])
    assert result.exit_code == 0
    assert "bench_rotary" in result.output and "drift_percussive" in result.output
    explicit = runner.invoke(app, ["presets", "--dir", str(SCENARIO_DIR)])
    # Two examples for each engine (the time-domain ones came with docs/PHASE3.md).
    assert explicit.output.count("\n") == 4
    assert "bench_rotary_time" in explicit.output and "drift_percussive_time" in explicit.output
    empty = runner.invoke(app, ["presets", "--dir", str(tmp_path)])
    assert empty.exit_code == 1


def test_presets_found_from_another_working_directory(tmp_path: Path) -> None:
    cwd = Path.cwd()
    os.chdir(tmp_path)
    try:
        result = runner.invoke(app, ["presets"])
    finally:
        os.chdir(cwd)
    assert result.exit_code == 0
    assert "bench_rotary" in result.output


# ------------------------------------------------------------------------ serve


def test_serve_without_the_web_packages_says_how_to_install(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "uvicorn", None)  # importing it now fails
    result = runner.invoke(app, ["serve", "--workspace", str(tmp_path / "ws")])
    assert result.exit_code == 1
    assert 'pip install "mwd-sim[web]"' in result.output
    assert not (tmp_path / "ws").exists()


def test_serve_starts_the_server_for_the_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import uvicorn

    seen: dict[str, Any] = {}

    def fake_run(application: Any, **options: Any) -> None:
        seen.update(options, app=application)

    monkeypatch.setattr(uvicorn, "run", fake_run)
    (tmp_path / "runs").mkdir()
    args = ["serve", str(tmp_path / "runs"), "--workspace", str(tmp_path / "ws"), "--port", "8123"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert (seen["host"], seen["port"]) == ("127.0.0.1", 8123)
    store = seen["app"].state.workspace
    assert store.root == (tmp_path / "ws").resolve() and store.extra == [
        (tmp_path / "runs").resolve()
    ]
    assert any(p["name"] == "bench_rotary" for p in store.presets())
    assert "serving on http://localhost:8123/" in result.output
    assert (
        "the API runs alone" in result.output
        or (seen["app"].state.static_dir / "index.html").is_file()
    )

    result = runner.invoke(app, ["serve", str(tmp_path / "missing"), "--workspace", str(tmp_path)])
    assert result.exit_code == 1 and "not a directory" in result.output


def test_serve_can_run_the_examples_that_the_workspace_lacks(
    monkeypatch: pytest.MonkeyPatch, bench_raw: dict[str, Any], tmp_path: Path
) -> None:
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda application, **options: None)
    presets = tmp_path / "presets"
    presets.mkdir()
    for name in ("one", "two"):
        raw = copy.deepcopy(bench_raw)
        raw["name"] = name
        raw["pattern"].update({"rows": 1, "cols": 1})
        (presets / f"{name}.yaml").write_text(yaml.safe_dump(raw))
    args = ["serve", "--workspace", str(tmp_path / "ws"), "--scenarios", str(presets)]
    result = runner.invoke(app, [*args, "--examples"])
    assert result.exit_code == 0, result.output
    assert "running the example one" in result.output and "(2 runs)" in result.output
    runs = sorted(p.name for p in (tmp_path / "ws" / "runs").iterdir())
    assert [name.split("-")[0] for name in runs] == ["one", "two"]
    # A second start runs nothing again; without the option nothing is run.
    result = runner.invoke(app, [*args, "--examples"])
    assert "running the example" not in result.output and "(2 runs)" in result.output
    result = runner.invoke(
        app, ["serve", "--workspace", str(tmp_path / "w2"), "--scenarios", str(presets)]
    )
    assert "(0 runs)" in result.output
    result = runner.invoke(app, ["serve", "--workspace", str(tmp_path / "ws"), "--host", "0.0.0.0"])
    assert "no authentication" in result.output
