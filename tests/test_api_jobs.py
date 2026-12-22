"""The API server: validation, run jobs, the rock preview, presets, the equipment
list, download and removal (docs/PHASE4.md, work item 5)."""

from __future__ import annotations

import copy
import io
import time
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from mwd_sim.api import create_app
from mwd_sim.cli import app as cli
from mwd_sim.store import Workspace

from .api_helpers import detail
from .conftest import SCENARIO_DIR
from .test_session import drift_raw

BENCH = (SCENARIO_DIR / "bench_rotary_time.yaml").read_text(encoding="utf-8")


def small(holes: int = 2, **changes: Any) -> str:
    """A short time-domain scenario as YAML."""
    raw = drift_raw(holes, 1.0)
    raw.update(changes)
    return yaml.safe_dump(raw, sort_keys=False)


def changed(path: str, value: Any, text: str = BENCH) -> str:
    """``text`` with the value at the dotted ``path`` replaced."""
    raw = yaml.safe_load(text)
    node = raw
    *parents, last = path.split(".")
    for part in parents:
        node = node[int(part)] if isinstance(node, list) else node[part]
    if isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value
    return yaml.safe_dump(raw, sort_keys=False)


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path / "ws", scenario_dirs=[SCENARIO_DIR])


@pytest.fixture
def client(ws: Workspace) -> TestClient:
    return TestClient(create_app(ws))


def wait(client: TestClient, job_id: str, seen: list[int] | None = None) -> dict[str, Any]:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if seen is not None and (not seen or seen[-1] != job["done"]):
            seen.append(job["done"])
        if job["state"] in ("done", "failed"):
            return job
        time.sleep(0.02)
    raise AssertionError("the job did not end")


def validate(client: TestClient, text: str) -> dict[str, Any]:
    response = client.post("/api/scenarios/validate", json={"yaml": text})
    assert response.status_code == 200, response.text
    return response.json()


# -------------------------------------------------------------------- validation


def test_a_valid_scenario_comes_back_filled_in(client: TestClient) -> None:
    result = validate(client, BENCH)
    assert result["ok"] and result["errors"] == [] and result["holes"] == 2
    scenario = result["scenario"]
    assert scenario["engine"]["kind"] == "time_domain"
    assert scenario["logging"]["depth_interval_m"] > 0  # a default, not in the file
    (limits,) = result["limits"]
    assert limits["config_id"] == "R1-A" and limits["method"] == "ROTARY"
    rows = {row["field"]: row for row in limits["settings"]}
    assert set(rows) == {"control.feed_force_kn", "control.feed_pressure_bar", "control.rpm"}
    assert (rows["control.rpm"]["low"], rows["control.rpm"]["high"]) == (75.0, 120.0)
    assert rows["control.rpm"]["unit"] == "rpm" and "RR_200" in rows["control.rpm"]["high_source"]
    assert rows["control.feed_force_kn"]["low"] < 130 < rows["control.feed_force_kn"]["high"]
    assert rows["control.feed_pressure_bar"]["low"] < rows["control.feed_pressure_bar"]["high"]


def test_validate_takes_a_mapping_and_gives_both_forms(client: TestClient) -> None:
    # From text: the mapping as read (no defaults) comes back with the text.
    result = validate(client, BENCH)
    assert result["yaml"] == BENCH
    raw = result["raw"]
    assert raw == yaml.safe_load(BENCH)
    assert "max_hole_time_s" not in raw["engine"]  # defaults are in "scenario" only
    assert result["scenario"]["engine"]["max_hole_time_s"] > 0

    # From the mapping (what a form edits): written as YAML with the keys in order.
    raw["pattern"]["cols"] = 3
    response = client.post("/api/scenarios/validate", json={"scenario": raw})
    assert response.status_code == 200
    again = response.json()
    assert again["ok"] and again["holes"] == 3
    assert yaml.safe_load(again["yaml"]) == raw
    assert list(yaml.safe_load(again["yaml"])["geology"]["units"]) == ["soft", "medium", "hard"]
    assert again["yaml"].index("schema_version") < again["yaml"].index("geology")
    assert validate(client, again["yaml"])["scenario"] == again["scenario"]

    # A mapping with a problem: the forms come back with the errors.
    raw["pattern"]["cols"] = 0
    bad = client.post("/api/scenarios/validate", json={"scenario": raw}).json()
    assert not bad["ok"] and bad["raw"]["pattern"]["cols"] == 0
    assert [item["loc"] for item in bad["errors"]] == ["pattern.bench_grid.cols"]

    # Text that is not YAML has no mapping; either form must be given, not both.
    broken = validate(client, "name: [unclosed\n")
    assert broken["raw"] is None and broken["yaml"] == "name: [unclosed\n"
    for body in ({}, {"yaml": BENCH, "scenario": raw}):
        response = client.post("/api/scenarios/validate", json=body)
        assert response.status_code == 422 and detail(response)["code"] == "invalid_request"


def test_equipment_lists_the_choices_of_enumerated_fields(client: TestClient) -> None:
    options = client.get("/api/equipment").json()["options"]
    assert options["pattern_types"] == ["bench_grid", "face_parallel", "fan", "hole_list"]
    assert options["feature_types"] == ["fracture_zone", "void", "joint", "thin_layer"]
    assert options["engine_kinds"] == ["quasi_static", "time_domain"]
    assert options["unit_classes"] == ["soft", "medium", "hard"]
    assert options["log_modes"] == ["depth", "time+depth"]


@pytest.mark.parametrize(
    ("path", "value", "loc", "words"),
    [
        ("equipment.0.control.rpm", 500, "equipment.0.control.rpm", "above the limit 120 rpm"),
        ("equipment.0.control.rpm", 20, "equipment.0.control.rpm", "below the limit 75 rpm"),
        (
            "equipment.0.control.feed_force_kn",
            900,
            "equipment.0.control.feed_force_kn",
            "above the limit",
        ),
        ("equipment.0.control.rpm", "fast", "equipment.0.control.rpm", "valid number"),
        (
            "geology.units.soft.ucs_mean_mpa",
            -3,
            "geology.units.soft.ucs_mean_mpa",
            "greater than 0",
        ),
        ("pattern.rows", 0, "pattern.bench_grid.rows", "greater than or equal to 1"),
        ("equipment.0.profile", "DX999", "equipment.0.profile", "unknown profile"),
        ("equipment.0.tool.id", "no_such_tool", "equipment.0.tool.id", "no_such_tool"),
        ("equipment.0.method", "LASER", "equipment.0.method", "Input should be"),
    ],
)
def test_problems_carry_their_field_path(
    client: TestClient, path: str, value: Any, loc: str, words: str
) -> None:
    result = validate(client, changed(path, value))
    assert not result["ok"] and result["scenario"] is None and result["limits"] == []
    found = {item["loc"]: item["msg"] for item in result["errors"]}
    assert loc in found, found
    assert words in found[loc]


def test_commands_and_syntax_errors_are_located(client: TestClient) -> None:
    commands = [{"hole_id": "H001", "t_s": 70.0, "type": "set", "rpm": 900}]
    result = validate(client, changed("operation", {"commands": commands}))
    (item,) = result["errors"]
    assert item["loc"] == "operation.commands.0.rpm" and "outside the operating" in item["msg"]

    commands = [{"hole_id": "H777", "t_s": 70.0, "type": "abort", "reason": "stopped"}]
    (item,) = validate(client, changed("operation", {"commands": commands}))["errors"]
    assert item["loc"] == "operation.commands.0.hole_id" and "not a hole" in item["msg"]

    (item,) = validate(client, "name: [unclosed\n")["errors"]
    assert item["loc"] == "" and "line 2" in item["msg"]
    (item,) = validate(client, "- just\n- a list\n")["errors"]
    assert "mapping" in item["msg"]
    two = changed("geology.units.soft.ucs_mean_mpa", -3, changed("equipment.0.control.rpm", "x"))
    assert len(validate(client, two)["errors"]) == 2


def test_bodies_are_limited(client: TestClient) -> None:
    response = client.post("/api/scenarios/validate", json={"yaml": "a: 1\n" * 300_000})
    assert response.status_code == 422 and detail(response)["code"] == "invalid_request"
    response = client.post("/api/scenarios/validate", json={"yaml": "a: 1", "path": "/etc"})
    assert response.status_code == 422 and detail(response)["errors"][0]["loc"] == "body.path"
    # YAML is read with safe_load: a tag that would build a Python object is an error.
    (item,) = validate(client, "name: !!python/object/apply:os.system ['true']\n")["errors"]
    assert "YAML" in item["msg"]


# -------------------------------------------------------------------------- jobs


def test_a_run_job_progresses_hole_by_hole(client: TestClient, ws: Workspace) -> None:
    response = client.post("/api/runs", json={"yaml": small(3), "name": "three holes"})
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["kind"] == "run" and job["total"] == 3 and job["state"] in ("queued", "running")
    seen: list[int] = []
    done = wait(client, job["job_id"], seen)
    assert done["state"] == "done" and done["done"] == done["total"] == 3 and not done["error"]
    assert seen == sorted(seen) and seen[-1] == 3
    run_id = done["run_id"]
    assert run_id.startswith("three-holes-")
    runs = {r["run_id"]: r for r in client.get("/api/runs").json()["runs"]}
    assert runs[run_id]["holes"] == 3 and runs[run_id]["kind"] == "simulated"
    assert not runs[run_id]["read_only"]
    assert client.get(f"/api/runs/{run_id}/holes/H003/interval").status_code == 200
    assert [j["job_id"] for j in client.get("/api/jobs").json()["jobs"]] == [job["job_id"]]
    assert list(ws.tmp_dir().iterdir()) == []


def test_progress_is_reported_after_every_hole(ws: Workspace) -> None:
    from mwd_sim.api.routes_scenarios import _run_job
    from mwd_sim.validation import check_scenario

    seen: list[tuple[int, int]] = []
    check = check_scenario(small(3))
    assert check.cfg is not None
    _run_job(ws, check.cfg, "x", lambda done, total: seen.append((done, total)))
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_the_scenario_of_an_api_run_reproduces_it(
    client: TestClient, ws: Workspace, tmp_path: Path
) -> None:
    job = client.post("/api/runs", json={"yaml": small(2)}).json()
    run_id = wait(client, job["job_id"])["run_id"]
    text = client.get(f"/api/runs/{run_id}/scenario").text
    (tmp_path / "again.yaml").write_text(text, encoding="utf-8")
    out = tmp_path / "again"
    args = ["run", str(tmp_path / "again.yaml"), "--out", str(out), "--no-plots"]
    assert CliRunner().invoke(cli, args).exit_code == 0
    first = ws.run_dir(run_id)
    names = sorted(p.relative_to(first).as_posix() for p in first.rglob("*.csv"))
    assert len(names) >= 10 and "log/sample.csv" in names
    assert names == sorted(p.relative_to(out).as_posix() for p in out.rglob("*.csv"))
    for name in names:
        assert (first / name).read_bytes() == (out / name).read_bytes(), name


def test_an_invalid_scenario_is_not_queued(client: TestClient, ws: Workspace) -> None:
    response = client.post("/api/runs", json={"yaml": changed("equipment.0.control.rpm", 500)})
    assert response.status_code == 422
    error = detail(response)
    assert error["code"] == "invalid_scenario"
    assert error["errors"][0]["loc"] == "equipment.0.control.rpm"
    assert client.get("/api/jobs").json() == {"jobs": []}
    assert client.get("/api/jobs/nope").status_code == 404


def test_a_failed_job_keeps_its_error_and_leaves_no_run(
    client: TestClient, ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    import mwd_sim.contract.writer as writer

    def broken(result: Any, out_dir: Path, **_: Any) -> None:
        (Path(out_dir) / "log").mkdir(parents=True)
        (Path(out_dir) / "log" / "hole.csv").write_text("half written")
        raise OSError("disk full")

    monkeypatch.setattr(writer, "write_run", broken)
    job = client.post("/api/runs", json={"yaml": small(1)}).json()
    failed = wait(client, job["job_id"])
    assert failed["state"] == "failed" and failed["error"] == "OSError: disk full"
    assert failed["run_id"] is None
    assert client.get("/api/runs").json() == {"runs": []}
    assert not ws.runs_dir.exists() or list(ws.runs_dir.iterdir()) == []
    assert list(ws.tmp_dir().iterdir()) == []
    monkeypatch.undo()
    job = client.post("/api/runs", json={"yaml": small(1)}).json()  # the queue goes on
    assert wait(client, job["job_id"])["state"] == "done"


def test_jobs_run_one_at_a_time(client: TestClient) -> None:
    first = client.post("/api/runs", json={"yaml": small(2), "name": "a"}).json()
    second = client.post("/api/runs", json={"yaml": small(1), "name": "b"}).json()
    states = set()
    while True:
        # The second job's state counts only if the first was still unfinished after it
        # was read: otherwise the first may end, and the second start, between the reads.
        state = client.get(f"/api/jobs/{second['job_id']}").json()["state"]
        if client.get(f"/api/jobs/{first['job_id']}").json()["state"] == "done":
            break
        states.add(state)
        time.sleep(0.01)
    assert states == {"queued"}
    assert wait(client, second["job_id"])["state"] == "done"


# ----------------------------------------------------------------------- preview


def test_the_preview_grid_is_the_grid_of_the_run(client: TestClient, ws: Workspace) -> None:
    text = small(1)
    job = client.post("/api/runs", json={"yaml": text}).json()
    run_id = wait(client, job["job_id"])["run_id"]
    response = client.post("/api/scenarios/geology-preview", json={"yaml": text})
    assert response.status_code == 200, response.text
    preview = response.json()
    stored_info = client.get(f"/api/runs/{run_id}/geology", params={"truth": 1}).json()
    assert {k: v for k, v in preview.items() if k not in ("preview_id", "seed")} == stored_info
    shape = tuple(preview["shape"])
    with np.load(ws.run_dir(run_id) / "truth" / "geology.npz") as stored:
        for field in preview["fields"]:
            path = f"/api/scenarios/geology-preview/{preview['preview_id']}/{field['name']}.bin"
            raw = client.get(path)
            assert raw.status_code == 200
            dtype = np.dtype(field["dtype"]).newbyteorder("<")
            values = np.frombuffer(raw.content, dtype=dtype).reshape(shape)
            assert np.array_equal(values, stored[field["name"]].astype(dtype)), field["name"]
    other = yaml.safe_load(text)
    other.pop("seeds", None)
    other["seed"] = preview["seed"] + 1
    second = client.post(
        "/api/scenarios/geology-preview", json={"yaml": yaml.safe_dump(other, sort_keys=False)}
    ).json()
    assert second["preview_id"] != preview["preview_id"] and second["seed"] == preview["seed"] + 1


def test_the_preview_needs_only_the_geology(client: TestClient) -> None:
    raw = yaml.safe_load(BENCH)
    partial = {"name": "draft", "seed": 3, "geology": copy.deepcopy(raw["geology"])}
    partial["equipment"] = [{"config_id": "half made"}]
    response = client.post("/api/scenarios/geology-preview", json={"yaml": yaml.safe_dump(partial)})
    assert response.status_code == 200 and response.json()["seed"] == 3
    partial["geology"]["units"]["soft"]["ucs_mean_mpa"] = -1
    response = client.post("/api/scenarios/geology-preview", json={"yaml": yaml.safe_dump(partial)})
    assert response.status_code == 422
    assert detail(response)["errors"][0]["loc"] == "geology.units.soft.ucs_mean_mpa"
    response = client.post("/api/scenarios/geology-preview", json={"yaml": "name: x\n"})
    assert response.status_code == 422 and detail(response)["errors"][0]["loc"] == "geology"
    gone = client.get("/api/scenarios/geology-preview/0000000000000000/unit_id.bin")
    assert gone.status_code == 404 and detail(gone)["code"] == "not_found"


# ----------------------------------------------------- presets and equipment


def test_presets_and_saved_scenarios(client: TestClient, ws: Workspace) -> None:
    presets = {p["name"]: p for p in client.get("/api/presets").json()["presets"]}
    assert {"bench_rotary", "bench_rotary_time", "drift_percussive"} <= set(presets)
    assert presets["bench_rotary"]["source"] == "preset"
    one = client.get("/api/presets/bench_rotary_time").json()
    assert one["yaml"] == BENCH and one["errors"] == []
    assert one["scenario"]["pattern"]["staggered"] is False  # a default, filled in

    saved = client.put("/api/presets/my_case", json={"yaml": small(1)})
    assert saved.status_code == 200 and saved.json()["source"] == "workspace"
    assert (ws.scenarios_dir / "my_case.yaml").read_text() == small(1)
    presets = {p["name"]: p for p in client.get("/api/presets").json()["presets"]}
    assert presets["my_case"]["source"] == "workspace"
    assert client.get("/api/presets/my_case").json()["yaml"] == small(1)
    # A draft that does not validate yet can be kept; a name of an example cannot.
    assert client.put("/api/presets/draft", json={"yaml": "name: draft\n"}).status_code == 200
    assert client.get("/api/presets/draft").json()["scenario"] is None
    taken = client.put("/api/presets/bench_rotary", json={"yaml": small(1)})
    assert taken.status_code == 409 and detail(taken)["code"] == "name_taken"
    bad = client.put("/api/presets/..%5Cx", json={"yaml": small(1)})
    assert bad.status_code == 400 and detail(bad)["code"] == "bad_name"
    assert client.put("/api/presets/y", json={"yaml": ": : :"}).status_code == 422
    assert client.get("/api/presets/unknown").status_code == 404


def test_equipment_catalog(client: TestClient) -> None:
    catalog = client.get("/api/equipment").json()
    assert catalog["methods"] == ["TH", "DTH", "ROTARY"]
    assert "const_rop" in catalog["control_modes"]
    tools = {t["tool_id"]: t for t in catalog["tools"]}
    tool = tools["RR_200-229_X30S30"]
    assert tool["methods"] == ["ROTARY"] and tool["rpm"] == [75.0, 120.0]
    assert tool["size_mm"] == [200.0, 229.0] and tool["source"]
    assert all(p["source"] for p in catalog["profiles"])
    assert {p["method"] for p in catalog["profiles"]} <= {"TH", "DTH", "ROTARY"}


# ---------------------------------------------------------- download and removal


def test_download_and_delete(client: TestClient, ws: Workspace, tmp_path: Path) -> None:
    job = client.post("/api/runs", json={"yaml": small(1), "name": "mine"}).json()
    run_id = wait(client, job["job_id"])["run_id"]
    response = client.get(f"/api/runs/{run_id}/download")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert f'filename="{run_id}.zip"' in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert {f"{run_id}/manifest.json", f"{run_id}/log/interval.csv"} <= names
        assert f"{run_id}/truth/geology.npz" in names
        stored = (ws.run_dir(run_id) / "log" / "interval.csv").read_bytes()
        assert archive.read(f"{run_id}/log/interval.csv") == stored
    assert list(ws.tmp_dir().iterdir()) == []

    assert client.delete(f"/api/runs/{run_id}").status_code == 204
    assert client.get(f"/api/runs/{run_id}").status_code == 404
    assert client.delete(f"/api/runs/{run_id}").status_code == 404
    assert not (ws.runs_dir / run_id).exists()


def test_read_only_runs_are_not_deleted(tmp_path: Path) -> None:
    from mwd_sim.contract.writer import write_run

    from .conftest import example

    outside = tmp_path / "elsewhere" / "kept"
    write_run(example("drift_percussive_time"), outside, plots=False)
    client = TestClient(create_app(Workspace(tmp_path / "ws", extra=[outside])))
    response = client.delete("/api/runs/kept")
    assert response.status_code == 403 and detail(response)["code"] == "read_only"
    assert (outside / "manifest.json").is_file()
    assert client.get("/api/runs/kept/download").status_code == 200
