"""The API server, reading (docs/PHASE4.md, work item 4)."""

from __future__ import annotations

import gzip
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from mwd_sim import __version__
from mwd_sim.api import create_app
from mwd_sim.contract.reader import read_run
from mwd_sim.report import kpi
from mwd_sim.store import Workspace

from .api_helpers import detail, make_workspace

RUN = "drift_percussive_time"
BASE = f"/api/runs/{RUN}"
TRUTH_NAMES = (
    "ucs_MPa",
    "unit_name",
    "rop_true_m_s",
    "wob_true_N",
    "x_bit_m",
    "h_bottom_m",
    "state_true",
    "wear_w",
    "cause",
)


@pytest.fixture(scope="module")
def ws(tmp_path_factory: pytest.TempPathFactory) -> Workspace:
    return make_workspace(tmp_path_factory.mktemp("ws"), (RUN, "bench_rotary_time", "bench_rotary"))


@pytest.fixture(scope="module")
def client(ws: Workspace) -> TestClient:
    return TestClient(create_app(ws))


def get(client: TestClient, path: str, **params: Any) -> Any:
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    assert "NaN" not in response.text
    return response.json()


def test_meta(client: TestClient) -> None:
    meta = get(client, "/api/meta")
    assert meta["version"] == __version__ and meta["contract_version"] == "1"
    channels = {c["name"]: c for c in meta["channels"]}
    assert channels["p_feed_A"]["display_unit"] == "bar"
    assert channels["p_feed_A"]["factor"] == pytest.approx(1e-5)
    assert [t["channel"] for t in meta["tracks"]["depth"]][:3] == ["rop_m_s", "p_perc", "p_feed_A"]
    assert meta["tracks"]["colors"]["measured"] == "#257de0"
    assert {b["bit"] for b in meta["quality_bits"]} >= {1, 2, 4, 8, 16, 32, 1024}


def test_run_list_and_summary(client: TestClient, ws: Workspace) -> None:
    runs = {r["run_id"]: r for r in get(client, "/api/runs")["runs"]}
    assert set(runs) == {RUN, "bench_rotary_time", "bench_rotary", "imported"}
    assert runs[RUN] == {
        "run_id": RUN,
        "name": RUN,
        "kind": "simulated",
        "engine": "time_domain",
        "holes": 6,
        "has_truth": True,
        "has_time_log": True,
        "created_utc": runs[RUN]["created_utc"],
        "read_only": False,
    }
    assert runs["imported"]["kind"] == "imported" and not runs["imported"]["has_truth"]
    assert runs["bench_rotary"]["holes"] == 96 and not runs["bench_rotary"]["has_time_log"]

    summary = get(client, BASE)
    data = ws.read(RUN)
    assert summary["run_id"] == RUN and summary["has_scenario"] and not summary["read_only"]
    assert summary["holes"]["hole_id"] == data.log["hole"]["hole_id"].tolist()
    assert summary["holes"]["plan_length_m"] == data.log["hole"]["plan_length_m"].tolist()
    assert summary["configs"]["method"] == ["TH"]
    assert summary["tool_runs"]["run_id"] == data.log["tool_run"]["run_id"].tolist()
    assert summary["has_truth"] and summary["has_geology"] and summary["has_time_log"]
    imported = get(client, "/api/runs/imported")
    assert not imported["has_scenario"] and imported["tables"]["truth"] == []


def test_scenario_text(client: TestClient) -> None:
    response = client.get(f"{BASE}/scenario")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/yaml")
    assert "name: drift_percussive_time" in response.text
    missing = client.get("/api/runs/imported/scenario")
    assert missing.status_code == 404 and detail(missing)["code"] == "not_found"


def test_interval_matches_the_table(client: TestClient, ws: Workspace) -> None:
    data = ws.read(RUN)
    rows = data.log["interval"][data.log["interval"]["hole_id"] == "H002"]
    plain = get(client, f"{BASE}/holes/H002/interval")
    assert set(plain) == {"hole_id", "rows", "columns"}
    assert plain["rows"] == len(rows)
    assert list(plain["columns"]) == list(rows.columns)
    for name in ("from_md_m", "rop_m_s", "p_feed_A", "quality", "state_main"):
        expected = [None if v != v else v for v in rows[name].tolist()]
        assert plain["columns"][name] == expected, name
    with_truth = get(client, f"{BASE}/holes/H002/interval", truth=1)
    assert with_truth["has_truth"] is True
    truth = data.truth["interval_truth"]
    truth = truth[truth["hole_id"] == "H002"]
    assert with_truth["truth"]["ucs_MPa"] == truth["ucs_MPa"].tolist()
    assert with_truth["truth"]["unit_name"] == truth["unit_name"].tolist()
    assert with_truth["columns"] == plain["columns"]


def test_sample_matches_the_table(client: TestClient, ws: Workspace) -> None:
    data = ws.read(RUN)
    rows = data.log["sample"][data.log["sample"]["hole_id"] == "H001"]
    plain = get(client, f"{BASE}/holes/H001/sample")
    assert plain["rows"] == plain["total_rows"] == len(rows) and plain["decimated"] is False
    assert plain["columns"]["t_s"] == rows["t_s"].tolist()
    assert plain["columns"]["state"] == rows["state"].tolist()
    assert plain["columns"]["feed_cmd"] == rows["feed_cmd"].tolist()
    assert "truth" not in plain
    picked = get(client, f"{BASE}/holes/H001/sample", columns="rpm,md_m", truth="true")
    assert list(picked["columns"]) == ["pass_id", "t_s", "seq", "md_m", "rpm"]
    whole = get(client, f"{BASE}/holes/H001/sample", truth=1)
    truth = data.truth["sample_truth"]
    assert whole["truth"]["x_bit_m"] == truth[truth["hole_id"] == "H001"]["x_bit_m"].tolist()


def test_events_and_detail_and_paths(client: TestClient, ws: Workspace) -> None:
    data = ws.read(RUN)
    events = data.log["event"][data.log["event"]["hole_id"] == "H001"]
    shown = get(client, f"{BASE}/holes/H001/events", truth=1)
    assert shown["columns"]["type"] == events["type"].tolist()
    assert shown["columns"]["t_start_s"] == events["t_start_s"].tolist()
    assert shown["has_truth"] and "md_start_m" in shown["truth"]

    one = get(client, f"{BASE}/holes/H001/detail", index=40)
    assert one["config_id"] == "J1-B1" and one["index"] == 40
    values = {v["name"]: v for v in one["values"]}
    row = data.log["interval"][data.log["interval"]["hole_id"] == "H001"].iloc[40]
    assert values["p_perc"]["value"] == pytest.approx(row["p_perc"], rel=1e-5)
    assert values["p_perc"]["kind"] == "sensor" and values["se_MPa"]["kind"] == "derived"
    assert "truth" not in one and "has_truth" not in one
    assert get(client, f"{BASE}/holes/H001/detail", index=40, truth=1)["truth"]["unit_name"]

    paths = get(client, f"{BASE}/paths", channel="rop_m_s")
    assert [h["hole_id"] for h in paths["holes"]] == data.log["hole"]["hole_id"].tolist()
    first = paths["holes"][0]
    rows = data.log["interval"][data.log["interval"]["hole_id"] == "H001"]
    assert first["points_m"][0] == pytest.approx(rows["e_m"].tolist())
    assert first["values"] == [None if v != v else v for v in rows["rop_m_s"].tolist()]
    assert paths["unit"]["unit"] == "m/min" and paths["range"][0] <= paths["range"][1]
    assert "values" not in get(client, f"{BASE}/paths")["holes"][0]

    assert get(client, f"{BASE}/holes/H001/prediction") == {
        "hole_id": "H001",
        "rows": 0,
        "columns": {},
    }


def test_kpi_matches_the_package(client: TestClient, ws: Workspace) -> None:
    data = ws.read(RUN)
    assert get(client, f"{BASE}/kpi") == json.loads(json.dumps(kpi.run_kpis(data.log)))
    with_truth = get(client, f"{BASE}/kpi", truth=1)
    assert with_truth["has_truth"] and with_truth["run"]["wear_per_m"] is not None
    assert get(client, f"{BASE}/kpi")["run"]["wear_per_m"] is None
    imported = get(client, "/api/runs/imported/kpi", truth=1)
    assert imported["has_truth"] is False and imported["run"]["new_length_m"] == pytest.approx(45.0)


def _strings(value: Any) -> set[str]:
    """Every key and string of a JSON value."""
    if isinstance(value, dict):
        return set(value) | set().union(*(_strings(v) for v in value.values()))
    if isinstance(value, list):
        return set().union(set(), *(_strings(v) for v in value[:50]))
    return {value} if isinstance(value, str) else set()


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/holes/H001/interval",
        "/holes/H001/sample",
        "/holes/H001/events",
        "/holes/H001/detail?index=10",
        "/holes/H001/prediction",
        "/paths?channel=rop_m_s",
        "/kpi",
        "/site",
    ],
)
def test_without_truth_no_truth_column_goes_out(client: TestClient, path: str) -> None:
    response = client.get(BASE + path)
    assert response.status_code == 200, response.text
    data = response.json()
    found = _strings(data)
    assert not found & set(TRUTH_NAMES), found & set(TRUTH_NAMES)
    assert "truth" not in data


def test_a_run_without_truth_says_so(client: TestClient) -> None:
    base = "/api/runs/imported"
    hole = get(client, base)["holes"]["hole_id"][0]
    data = get(client, f"{base}/holes/{hole}/interval", truth=1)
    assert data["has_truth"] is False and "truth" not in data
    assert get(client, f"{base}/holes/{hole}/events", truth=1)["has_truth"] is False
    assert get(client, f"{base}/holes/{hole}/detail", index=0, truth=1)["has_truth"] is False
    assert get(client, f"{base}/geology", truth=1) == {"has_truth": False}
    response = client.get(f"{base}/geology/unit_id.bin", params={"truth": 1})
    assert response.status_code == 404 and detail(response)["code"] == "not_found"
    response = client.get(f"{base}/holes/{hole}/sample")
    assert response.status_code == 404 and "no time log" in detail(response)["message"]


def test_geology_fields_are_the_grid(client: TestClient, ws: Workspace) -> None:
    info = get(client, f"{BASE}/geology", truth=1)
    shape = tuple(info["shape"])
    with np.load(ws.run_dir(RUN) / "truth" / "geology.npz") as stored:
        assert shape == stored["unit_id"].shape
        assert info["origin_m"] == stored["origin_m"].tolist()
        assert info["cell_m"] == stored["cell_m"].tolist()
        assert info["unit_names"] == [str(v) for v in stored["unit_names"]]
        assert [f["name"] for f in info["fields"]] == [
            "unit_id",
            "is_void",
            "ucs_MPa",
            "abrasivity",
            "fracture_index",
        ]
        for field in info["fields"]:
            response = client.get(f"{BASE}/geology/{field['name']}.bin", params={"truth": 1})
            assert response.status_code == 200
            assert response.headers["content-type"] == "application/octet-stream"
            dtype = np.dtype(field["dtype"]).newbyteorder("<")
            assert len(response.content) == int(np.prod(shape)) * dtype.itemsize
            values = np.frombuffer(response.content, dtype=dtype).reshape(shape)  # C order
            expected = stored[field["name"]]
            assert np.array_equal(values, expected.astype(dtype)), field["name"]
            assert field["min"] == pytest.approx(float(expected.min()), rel=1e-5)
    kinds = [s["type"] for s in info["structures"]]
    scenario = read_run(ws.run_dir(RUN))  # the run itself is unchanged by reading
    assert scenario.grid is not None and len(kinds) == len(info["structures"])
    for structure in info["structures"]:
        if structure["type"] != "void":
            assert np.linalg.norm(structure["normal"]) == pytest.approx(1.0, abs=1e-5)
            assert structure["normal"][2] >= 0.0


def test_geology_is_truth_data(client: TestClient) -> None:
    for path in ("/geology", "/geology/ucs_MPa.bin"):
        response = client.get(BASE + path)
        assert response.status_code == 400 and detail(response)["code"] == "truth_required"
    response = client.get(f"{BASE}/geology/density.bin", params={"truth": 1})
    assert response.status_code == 404 and "no field 'density'" in detail(response)["message"]


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/api/runs/nope", 404, "not_found"),
        ("/api/runs/nope/holes/H001/interval", 404, "not_found"),
        (f"{BASE}/holes/H999/interval", 404, "not_found"),
        (f"{BASE}/holes/H999/sample", 404, "not_found"),
        (f"{BASE}/holes/H999/events", 404, "not_found"),
        (f"{BASE}/holes/H001/detail?index=100000", 404, "not_found"),
        (f"{BASE}/paths?channel=nothing", 404, "not_found"),
        ("/api/runs/..%2F..%2Fetc", 404, "not_found"),  # not a run path at all
        ("/api/runs/a..b", 400, "bad_name"),
        ("/api/runs/.hidden", 400, "bad_name"),
        ("/api/nothing/here", 404, "not_found"),
        (f"{BASE}/holes/H001/detail", 422, "invalid_request"),
        (f"{BASE}/holes/H001/detail?index=-1", 422, "invalid_request"),
    ],
)
def test_errors_have_one_shape(client: TestClient, path: str, status: int, code: str) -> None:
    response = client.get(path)
    assert response.status_code == status, response.text
    error = detail(response)
    assert error["code"] == code and error["message"]
    if status == 422:
        assert error["errors"][0]["loc"] == "query.index"


def test_large_answers_are_gzipped(client: TestClient) -> None:
    response = client.get(f"{BASE}/holes/H001/sample", headers={"Accept-Encoding": "gzip"})
    assert response.headers["content-encoding"] == "gzip"
    raw = len(response.content)
    assert raw > 100_000 and len(gzip.compress(response.content)) < raw / 3


def test_without_the_ui_bundle_the_root_says_how_to_build(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200 and "npm run build" in response.text
    assert client.get("/viewer/some-run").status_code == 200
    assert client.get("/api/openapi.json").json()["info"]["title"] == "mwd-sim"


def test_the_ui_bundle_is_served(ws: Workspace, tmp_path: Path) -> None:
    static = tmp_path / "dist"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html>the app</html>")
    (static / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("no")
    client = TestClient(create_app(ws, static))
    assert client.get("/").text == "<html>the app</html>"
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/viewer/x").text == "<html>the app</html>"  # client-side route
    assert client.get("/%2E%2E/secret.txt").text == "<html>the app</html>"
    assert client.get("/api/meta").status_code == 200


def timed(client: TestClient, path: str) -> float:
    """Seconds of the second request (the run is in memory by then)."""
    assert client.get(path).status_code == 200
    best = 1e9
    for _ in range(3):
        started = time.perf_counter()
        response = client.get(path)
        best = min(best, time.perf_counter() - started)
        assert response.status_code == 200
    return best


def test_response_times(client: TestClient, ws: Workspace) -> None:
    hole = ws.read("bench_rotary_time").log["hole"]
    assert hole["plan_length_m"].iloc[0] == 15.0  # the 15 m hole of the work order
    assert timed(client, "/api/runs/bench_rotary_time/holes/H001/interval") < 0.05
    assert timed(client, "/api/runs/bench_rotary_time/holes/H001/sample?truth=1") < 0.5
    assert len(ws.read("bench_rotary").log["hole"]) == 96
    assert timed(client, "/api/runs/bench_rotary") < 0.2


def test_the_openapi_document_lists_the_routes() -> None:
    from mwd_sim.api.openapi import document

    paths = document()["paths"]
    assert "/api/runs/{run_id}/holes/{hole_id}/interval" in paths
    assert all(path.startswith("/api/") for path in paths)


def test_the_openapi_document_does_not_depend_on_the_python_version() -> None:
    """The UI types are generated from the document and CI checks that they are up to
    date: status phrases of ``http`` (they differ between Python versions) stay out."""
    import json
    from http import HTTPStatus

    from mwd_sim.api.openapi import document

    text = json.dumps(document())
    for phrase in ("Unprocessable", HTTPStatus(422).phrase, HTTPStatus(404).phrase):
        assert phrase not in text


def test_the_site_of_a_run(client: TestClient) -> None:
    """The site and the rig as the scenario of the run gives them, and the gauges of
    its time log (docs/PHASE5.md, design 6)."""
    data = get(client, BASE + "/site")
    assert (data["site"]["kind"], data["rig"]["kind"], data["rig"]["method"]) == (
        "drift",
        "jumbo",
        "TH",
    )
    assert len(data["site"]["holes"]) == 6
    assert [gauge["channel"] for gauge in data["gauges"]][-1] == "p_perc"
    assert data["warning_states"] == ["LIMIT", "ANTI_JAM", "FAULT"]
    bench = get(client, "/api/runs/bench_rotary_time/site")
    assert (bench["site"]["kind"], bench["rig"]["kind"]) == ("bench", "surface")
    assert [gauge["channel"] for gauge in bench["gauges"]][-1] == "air_p"
    # A run without a time log has no gauges; its site is that of its scenario.
    static = get(client, "/api/runs/bench_rotary/site")
    assert static["site"]["kind"] == "bench" and len(static["site"]["holes"]) == 96
    assert static["gauges"] == []
    # An imported log has no scenario: nothing to draw, and that is not an error.
    imported = get(client, "/api/runs/imported/site")
    assert (imported["site"], imported["rig"], imported["gauges"]) == (None, None, [])
    assert client.get("/api/runs/nothing/site").status_code == 404
