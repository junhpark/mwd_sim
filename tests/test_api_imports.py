"""Uploading a site log (docs/PHASE4.md, design 3, work item 12)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from mwd_sim.api import create_app, routes_imports
from mwd_sim.store import Workspace

from .api_helpers import detail as _detail
from .conftest import SCENARIO_DIR

EXAMPLE_DIR = Path(__file__).resolve().parents[1] / "examples" / "import"


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path / "ws", scenario_dirs=[SCENARIO_DIR])


@pytest.fixture
def client(ws: Workspace) -> TestClient:
    return TestClient(create_app(ws))


def upload(
    client: TestClient,
    log: str = "vendor_log.csv",
    mapping: str | bytes = "mapping.yaml",
    **fields: Any,
) -> Any:
    text = (EXAMPLE_DIR / mapping).read_bytes() if isinstance(mapping, str) else mapping
    files = {
        "file": (log, (EXAMPLE_DIR / log).read_bytes(), "text/csv"),
        "mapping": ("mapping.yaml", text, "application/yaml"),
    }
    return client.post("/api/imports", files=files, data=fields)


def detail(response: Any, status: int) -> dict[str, Any]:
    assert response.status_code == status, response.text
    return _detail(response)


def changed(name: str, **columns: Any) -> bytes:
    data = yaml.safe_load((EXAMPLE_DIR / name).read_text(encoding="utf-8"))
    data["columns"].update(columns)
    return yaml.safe_dump(data).encode()


def test_a_depth_log_becomes_a_run_without_truth(client: TestClient, ws: Workspace) -> None:
    response = upload(client)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["ok"] and result["findings"] == [] and result["table"] == "interval"
    assert result["rows"]["interval"] > 100 and result["rows"]["hole"] == 3
    run_id = result["run_id"]
    assert run_id.startswith("example_import-")
    assert sorted(p.name for p in ws.run_dir(run_id).iterdir()) == ["log", "manifest.json"]

    summary = client.get(f"/api/runs/{run_id}").json()
    assert summary["kind"] == "imported" and summary["has_truth"] is False
    assert summary["holes"]["hole_id"] == ["H001", "H002", "H003"]
    listed = client.get("/api/runs").json()["runs"]
    assert [(run["run_id"], run["kind"]) for run in listed] == [(run_id, "imported")]
    table = client.get(f"/api/runs/{run_id}/holes/H001/interval").json()
    assert 1.0e6 < table["columns"]["p_feed_A"][5] < 4.0e7  # Pa
    # Asking for truth gives none: the run has none.
    asked = client.get(f"/api/runs/{run_id}/holes/H001/interval", params={"truth": 1}).json()
    assert asked.get("truth") in (None, {}) and "ucs_MPa" not in asked["columns"]
    assert list(ws.tmp_dir().iterdir()) == []


def test_a_time_log_becomes_a_run_with_samples(client: TestClient) -> None:
    response = upload(client, "vendor_time_log.csv", "mapping_time.yaml", name="my site log")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["ok"] and result["table"] == "sample"
    assert result["rows"]["sample"] == 1691 and result["rows"]["interval"] == 60
    run_id = result["run_id"]
    assert run_id.startswith("my-site-log-") or run_id.startswith("my_site_log-")

    summary = client.get(f"/api/runs/{run_id}").json()
    assert summary["kind"] == "imported" and summary["has_truth"] is False
    assert summary["has_time_log"] is True and run_id.startswith(summary["name"] + "-")
    # No scenario: no site and no rig, and gauges on the scales of the log itself.
    described = client.get(f"/api/runs/{run_id}/site").json()
    assert (described["site"], described["rig"]) == (None, None)
    assert [g["channel"] for g in described["gauges"]] == [
        "rop_m_s",
        "p_feed_A",
        "p_rot_in",
        "rpm",
        "air_p",
    ]
    assert all(g["bands"] == [] for g in described["gauges"])
    # The scales hold the bulk of the log, not the spikes of its sensors (400 bar here).
    assert {g["channel"]: g["max"] for g in described["gauges"]}["p_feed_A"] == 200.0
    sample = client.get(f"/api/runs/{run_id}/holes/H001/sample").json()
    columns = sample["columns"]
    assert {"t_s", "md_m", "bottom_m", "rop_m_s", "p_feed_A", "state"} <= set(columns)
    assert max(columns["bottom_m"]) == pytest.approx(3.0, abs=2e-3)
    interval = client.get(f"/api/runs/{run_id}/holes/H001/interval").json()["columns"]
    assert len(interval["from_md_m"]) == 60 and interval["wob_N"][30] > 0
    kpi = client.get(f"/api/runs/{run_id}/kpi").json()
    assert kpi["run"]["new_length_m"] == pytest.approx(3.0, abs=2e-3)


def test_wrong_units_show_as_findings_of_the_checker(client: TestClient, ws: Workspace) -> None:
    # Bar values into a column that is stored in Pa.
    wrong = changed("mapping.yaml", p_feed_A={"source": "Feed pressure [bar]", "scale": 1.0})
    response = upload(client, mapping=wrong)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["ok"] is False and result["run_id"] is None
    assert [(f["check"], f["severity"], f["hole_id"]) for f in result["findings"]] == [
        ("unit", "error", "H001"),
        ("unit", "error", "H002"),
        ("unit", "error", "H003"),
    ]
    assert "p_feed_A" in result["findings"][0]["message"]
    assert "stored in Pa" in result["findings"][0]["message"]
    assert client.get("/api/runs").json()["runs"] == []
    assert list(ws.tmp_dir().iterdir()) == []

    # The same for a time log: the depth log that the importer makes is checked.
    wrong = changed("mapping_time.yaml", p_feed_A={"source": "Feed pressure [bar]", "scale": 1.0})
    result = upload(client, "vendor_time_log.csv", wrong).json()
    assert result["ok"] is False and result["findings"][0]["check"] == "unit"

    # The run can be kept anyway, to look at it.
    kept = upload(client, "vendor_time_log.csv", wrong, keep="true").json()
    assert kept["ok"] is False and kept["run_id"] and kept["findings"]
    assert client.get(f"/api/runs/{kept['run_id']}").json()["kind"] == "imported"


def test_a_mapping_or_a_file_that_does_not_fit_is_refused(
    client: TestClient, ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = detail(upload(client, mapping=b"columns: [1, 2"), 422)
    assert found["code"] == "invalid_mapping" and "not YAML" in found["message"]
    assert detail(upload(client, mapping=b"- a\n- b\n"), 422)["code"] == "invalid_mapping"

    found = detail(upload(client, mapping=changed("mapping.yaml", ucs_MPa="UCS")), 422)
    assert found["code"] == "invalid_mapping"
    assert "columns.ucs_MPa: not a column of the interval table" in found["errors"][0]["msg"]

    # The mapping names a column that the file does not have.
    found = detail(upload(client, "vendor_time_log.csv", "mapping.yaml"), 422)
    assert found["code"] == "invalid_import" and "source columns not found" in found["message"]
    found = detail(
        upload(client, "vendor_time_log.csv", changed("mapping_time.yaml", state="Rods")), 422
    )
    assert found["code"] == "invalid_import" and "are not states" in found["message"]

    assert client.post("/api/imports", files={"file": ("a.csv", b"x")}).status_code == 422
    monkeypatch.setattr(routes_imports, "MAX_IMPORT_BYTES", 1000)
    found = detail(upload(client), 413)
    assert found["code"] == "too_large" and "log" in found["message"]
    monkeypatch.setattr(routes_imports, "MAX_MAPPING_BYTES", 100)
    assert detail(upload(client), 413)["code"] == "too_large"

    assert client.get("/api/runs").json()["runs"] == []
    assert list(ws.tmp_dir().iterdir()) == []
    assert sorted(p.name for p in ws.root.parent.iterdir()) == ["ws"]


def test_the_file_name_cannot_leave_the_workspace(client: TestClient, ws: Workspace) -> None:
    files = {
        "file": ("../../outside.csv", (EXAMPLE_DIR / "vendor_log.csv").read_bytes(), "text/csv"),
        "mapping": ("../m.yaml", (EXAMPLE_DIR / "mapping.yaml").read_bytes(), "text/yaml"),
    }
    result = client.post("/api/imports", files=files, data={"name": "../../x"}).json()
    assert result["ok"] and "/" not in result["run_id"] and ".." not in result["run_id"]
    assert ws.run_dir(result["run_id"]).parent == ws.runs_dir
    assert sorted(p.name for p in ws.root.parent.iterdir()) == ["ws"]
