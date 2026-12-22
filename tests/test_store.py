"""The workspace (docs/PHASE4.md, design 2): run directories, presets, comparisons."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from mwd_sim.contract.writer import write_run
from mwd_sim.store import NotInStore, StoreError, Workspace, check_name, dump_yaml, slug

from .conftest import SCENARIO_DIR, example


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path / "ws", scenario_dirs=[SCENARIO_DIR])


def add_run(ws: Workspace, name: str = "drift_percussive_time", kind: str = "simulated") -> str:
    run_id, path = ws.new_run_dir(name)
    write_run(example(name), path, plots=False, kind=kind)
    return run_id


def test_the_workspace_makes_its_directories(workspace: Workspace) -> None:
    assert sorted(p.name for p in workspace.root.iterdir()) == [
        "bundles",
        "compare",
        "runs",
        "scenarios",
    ]
    assert workspace.list_runs() == []


def test_runs_are_listed_read_and_deleted(workspace: Workspace) -> None:
    run_id = add_run(workspace, kind="manual")
    assert re.fullmatch(r"drift_percussive_time-\d{8}-\d{6}-[0-9a-f]{4}", run_id)
    (info,) = workspace.list_runs()
    assert info.run_id == run_id and info.name == "drift_percussive_time"
    assert (info.kind, info.engine, info.holes) == ("manual", "time_domain", 6)
    assert info.has_truth and info.has_time_log and not info.read_only
    assert workspace.info(run_id) == info
    data = workspace.read(run_id)
    assert data.kind == "manual" and len(data.log["hole"]) == 6
    assert workspace.read(run_id) is data  # kept in memory
    text = workspace.scenario_text(run_id)
    assert text is not None and yaml.safe_load(text)["name"] == "drift_percussive_time"
    workspace.delete(run_id)
    assert workspace.list_runs() == []
    with pytest.raises(NotInStore):
        workspace.read(run_id)


def test_a_changed_run_is_read_again(workspace: Workspace) -> None:
    import os

    run_id = add_run(workspace)
    data = workspace.read(run_id)
    manifest = workspace.run_dir(run_id) / "manifest.json"
    stamp = manifest.stat().st_mtime + 5
    os.utime(manifest, (stamp, stamp))
    assert workspace.read(run_id) is not data


def test_the_cache_keeps_the_last_few_runs(tmp_path: Path) -> None:
    ws = Workspace(tmp_path / "ws", cache_size=1)
    first, second = add_run(ws), add_run(ws)
    assert first != second
    a = ws.read(first)
    ws.read(second)
    assert ws.read(first) is not a


@pytest.mark.parametrize(
    "run_id",
    [
        "..",
        "../x",
        "a/../../x",
        "/etc",
        "/etc/passwd",
        "a/b",
        "a\\b",
        "",
        ".hidden",
        "x" * 200,
        "a b",
    ],
)
def test_run_ids_that_leave_the_workspace_are_refused(workspace: Workspace, run_id: str) -> None:
    add_run(workspace)
    for call in (workspace.run_dir, workspace.read, workspace.delete, workspace.scenario_text):
        with pytest.raises(StoreError, match="not valid"):
            call(run_id)


def test_a_link_out_of_the_workspace_is_refused(workspace: Workspace, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    write_run(example("drift_percussive_time"), outside, plots=False)
    (workspace.runs_dir / "linked").symlink_to(outside, target_is_directory=True)
    with pytest.raises(StoreError, match="outside"):
        workspace.read("linked")
    with pytest.raises(StoreError, match="outside"):
        workspace.delete("linked")
    assert (outside / "log" / "interval.csv").is_file()


def test_unknown_runs_are_not_found(workspace: Workspace) -> None:
    with pytest.raises(NotInStore, match="run 'nope' is not in the workspace"):
        workspace.read("nope")
    (workspace.runs_dir / "empty").mkdir()
    with pytest.raises(NotInStore):
        workspace.read("empty")  # not a run directory


def test_outside_runs_are_listed_read_only(tmp_path: Path) -> None:
    parent = tmp_path / "out"
    write_run(example("drift_percussive_time"), parent / "one", plots=False)
    write_run(example("bench_rotary_time"), parent / "two", plots=False)
    single = tmp_path / "single"
    write_run(example("bench_rotary_time"), single, plots=False)
    ws = Workspace(tmp_path / "ws", extra=[parent, single])
    own = add_run(ws)
    runs = {r.run_id: r for r in ws.list_runs()}
    assert set(runs) == {"one", "two", "single", own}
    assert runs["one"].read_only and not runs[own].read_only
    assert ws.read("two").name == "bench_rotary_time"
    with pytest.raises(StoreError, match="read-only"):
        ws.delete("single")
    assert (single / "manifest.json").is_file()
    # A name that the workspace has already goes on with a number.
    (ws.runs_dir / "one").mkdir()
    write_run(example("drift_percussive_time"), ws.runs_dir / "one", plots=False)
    assert {"one", "one~2"} <= {r.run_id for r in ws.list_runs()}
    assert ws.is_read_only("one~2") and not ws.is_read_only("one")


def test_presets_come_from_the_repository_and_the_workspace(workspace: Workspace) -> None:
    names = {p["name"]: p for p in workspace.presets()}
    assert {"bench_rotary", "drift_percussive", "bench_rotary_time"} <= set(names)
    assert names["bench_rotary"]["source"] == "preset" and names["bench_rotary"]["note"]
    text = workspace.preset_text("bench_rotary_time")
    assert yaml.safe_load(text)["name"] == "bench_rotary_time"
    workspace.save_scenario("mine", text.replace("bench_rotary_time", "mine"))
    assert next(p for p in workspace.presets() if p["name"] == "mine")["source"] == "workspace"
    assert "mine" in workspace.preset_text("mine")
    with pytest.raises(NotInStore):
        workspace.preset_text("nothing")
    for bad in ("../bench_rotary", "/etc/passwd", "a/b"):
        with pytest.raises(StoreError):
            workspace.preset_text(bad)
        with pytest.raises(StoreError):
            workspace.save_scenario(bad, "x")


def test_comparisons_are_kept_as_json(workspace: Workspace) -> None:
    compare_id = workspace.new_compare_id("modes")
    workspace.save_compare(compare_id, {"base": "x", "runs": ["a", "b"], "이름": "비교"})
    assert workspace.read_compare(compare_id)["runs"] == ["a", "b"]
    assert workspace.list_compares() == [compare_id]
    assert "비교" in (workspace.compare_dir / f"{compare_id}.json").read_text(encoding="utf-8")
    with pytest.raises(NotInStore):
        workspace.read_compare("missing")
    with pytest.raises(StoreError):
        workspace.read_compare("../runs/x")


def test_names() -> None:
    assert slug("T07 flush/only: 한글") == "T07-flush-only"
    assert slug("../..") == "run" and slug("") == "run"
    assert check_name("a.b_c-1") == "a.b_c-1"
    for bad in ("a..b", "-a", ".a", "a/b"):
        with pytest.raises(StoreError):
            check_name(bad)
    data = {"z": 1, "a": {"y": 2, "b": 3}}
    assert list(yaml.safe_load(dump_yaml(data))) == ["z", "a"]
    assert dump_yaml(data).index("z") < dump_yaml(data).index("a:")


def test_the_manifest_holds_the_kind_and_the_commands(tmp_path: Path) -> None:
    from mwd_sim.config import Scenario
    from mwd_sim.engine.session import ManualSession

    from .test_session import drift_raw

    session = ManualSession(Scenario.model_validate(drift_raw()))
    session.advance(70.0)
    session.submit({"type": "flush_only", "duration_s": 3})
    session.advance(1.0)
    session.submit({"type": "stop", "duration_s": 3})
    result = session.finish()
    write_run(result, tmp_path / "manual", plots=False, kind="manual")
    manifest = json.loads((tmp_path / "manual" / "manifest.json").read_text())
    assert manifest["kind"] == "manual"
    assert [(c["type"], c["taken"]) for c in manifest["commands"]] == [
        ("flush_only", True),
        ("stop", False),
        ("abort", True),
    ]
    write_run(example("drift_percussive_time"), tmp_path / "plain", plots=False)
    plain = json.loads((tmp_path / "plain" / "manifest.json").read_text())
    assert plain["kind"] == "simulated" and "commands" not in plain


def test_a_run_that_is_removed_while_it_is_read_is_not_found(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mwd_sim import store

    run_id = add_run(workspace)

    def vanish(path: Path) -> None:
        raise FileNotFoundError(path / "truth" / "tool_truth.csv")

    monkeypatch.setattr(store, "read_run", vanish)
    with pytest.raises(NotInStore, match="not in the workspace"):
        workspace.read(run_id)
