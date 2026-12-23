"""Strategy comparison (docs/PHASE4.md, design 6, work item 11)."""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from mwd_sim.api import create_app
from mwd_sim.config import Scenario
from mwd_sim.report import compare, kpi
from mwd_sim.store import Workspace

from .api_helpers import detail
from .conftest import SCENARIO_DIR
from .test_session import bench_raw

VARIANTS = [
    {
        "name": "const_rop",
        "changes": {
            "equipment.0.control.mode": "const_rop",
            "equipment.0.control.rop_m_per_min": 0.8,
        },
    },
    {"name": "slow", "changes": {"equipment.0.control.rpm": 80}},
]


def text_of(raw: dict[str, Any]) -> str:
    return yaml.safe_dump(raw, sort_keys=False)


@pytest.fixture
def client(ws: Workspace) -> TestClient:
    return TestClient(create_app(ws))


def wait(client: TestClient, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["state"] in ("done", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError("the job did not end")


def run_comparison(client: TestClient) -> dict[str, Any]:
    """A finished comparison of a two-hole scenario with two variants."""
    body = {"yaml": text_of(bench_raw(2, 1.5)), "variants": VARIANTS, "name": "modes"}
    response = client.post("/api/compare", json=body)
    assert response.status_code == 202, response.text
    job = response.json()
    assert (job["kind"], job["total"]) == ("compare", 6)
    done = wait(client, job["job_id"])
    assert done["state"] == "done" and done["done"] == 6, done
    assert done["run_id"] is None  # the result is a comparison, not a run
    return client.get(f"/api/compare/{done['result_id']}", params={"truth": 1}).json()


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory) -> tuple[Workspace, dict[str, Any]]:
    """One comparison for the tests that only read it: the workspace and the result."""
    ws = Workspace(tmp_path_factory.mktemp("compare") / "ws", scenario_dirs=[SCENARIO_DIR])
    return ws, run_comparison(TestClient(create_app(ws)))


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path / "ws", scenario_dirs=[SCENARIO_DIR])


@pytest.fixture
def compared(shared: tuple[Workspace, dict[str, Any]], ws: Workspace) -> dict[str, Any]:
    """The comparison, in a workspace of the test's own (a copy, which it may change)."""
    shutil.copytree(shared[0].root, ws.root, dirs_exist_ok=True)
    return shared[1]


def test_the_variants_are_drilled_in_the_same_rock(compared: dict[str, Any], ws: Workspace) -> None:
    rows = compared["rows"]
    assert [row["name"] for row in rows] == ["base", "const_rop", "slow"]
    assert rows[0]["changes"] == {} and rows[1]["changes"] == VARIANTS[0]["changes"]
    assert compared["holes"] == ["H001", "H002"]
    grids = [(ws.run_dir(row["run_id"]) / "truth" / "geology.npz").read_bytes() for row in rows]
    assert grids[0] == grids[1] == grids[2]
    # The runs are in the workspace under the name of the comparison and the variant,
    # and their scenarios differ in what the variant changes.
    modes = []
    for row in rows:
        run = ws.read(row["run_id"])
        cfg = Scenario.model_validate(
            yaml.safe_load((ws.run_dir(row["run_id"]) / "scenario.yaml").read_text("utf-8"))
        )
        assert cfg.name == f"modes-{row['name']}" and row["run_id"].startswith(cfg.name)
        assert list(run.log["hole"]["hole_id"]) == ["H001", "H002"]
        modes.append(cfg.equipment[0].control.mode)
    assert modes == ["const_feed_force", "const_rop", "const_feed_force"]


def test_the_figures_are_those_of_the_kpi_module(
    compared: dict[str, Any], client: TestClient, ws: Workspace
) -> None:
    assert [m["key"] for m in compared["metrics"]] == [key for key, _, _ in kpi.METRICS]
    assert compared["has_truth"] is True
    for row in compared["rows"]:
        run = ws.read(row["run_id"])
        expected = kpi.run_kpis(run.log, run.truth)["run"]
        assert row["kpi"] == pytest.approx(expected, nan_ok=True)
        assert row["kpi"]["wear_per_m"] is not None and row["methods"] == ["ROTARY"]
        # The same numbers as the figures of the run itself.
        own = client.get(f"/api/runs/{row['run_id']}/kpi", params={"truth": 1}).json()
        assert own["run"] == row["kpi"]
    rates = [row["kpi"]["productivity_drilling_m_per_h"] for row in compared["rows"]]
    assert len({round(rate, 3) for rate in rates}) == 3  # the strategies differ

    # Without truth=1 the wear is not sent.
    plain = client.get(f"/api/compare/{compared['compare_id']}").json()
    assert plain["has_truth"] is False
    assert all(row["kpi"]["wear_per_m"] is None for row in plain["rows"])
    assert plain["yaml"] == text_of(bench_raw(2, 1.5))


def test_the_list_has_the_comparisons_and_the_examples(
    compared: dict[str, Any], client: TestClient
) -> None:
    listed = client.get("/api/compare").json()
    assert [(c["compare_id"], c["name"], c["variants"]) for c in listed["comparisons"]] == [
        (compared["compare_id"], "modes", ["base", "const_rop", "slow"])
    ]
    example = {e["name"]: e for e in listed["examples"]}["bench_modes"]
    assert example["base"] == "bench_rotary_time"
    assert [v["name"] for v in example["variants"]] == ["const_rop", "rot_pressure_feed"]
    # The example is a valid comparison of its preset.
    raw = yaml.safe_load(client.get("/api/presets/bench_rotary_time").json()["yaml"])
    variants = [compare.Variant.model_validate(v) for v in example["variants"]]
    modes = [
        cfg.equipment[0].control.mode for _, _, cfg in compare.variant_scenarios(raw, variants)
    ]
    assert modes == ["const_feed_force", "const_rop", "rot_pressure_feed"]


def test_a_run_that_was_removed_leaves_its_row(
    compared: dict[str, Any], client: TestClient
) -> None:
    gone = compared["rows"][2]["run_id"]
    assert client.delete(f"/api/runs/{gone}").status_code == 204
    again = client.get(f"/api/compare/{compared['compare_id']}").json()
    assert [row["missing"] for row in again["rows"]] == [False, False, True]
    assert again["rows"][2]["kpi"] is None and again["rows"][2]["run_id"] == gone
    assert again["holes"] == ["H001", "H002"]


@pytest.mark.parametrize(
    ("variants", "code", "words"),
    [
        ([{"name": "v", "changes": {"geology.layering.dip_deg": 3}}], "invalid_request", "rock"),
        ([{"name": "v", "changes": {"seeds.geology": 3}}], "invalid_request", "seeds"),
        ([{"name": "v", "changes": {"pattern.cols": 3}}], "invalid_request", "holes"),
        ([{"name": "base", "changes": {"equipment.0.control.rpm": 80}}], "invalid_request", "base"),
        ([{"name": "v", "changes": {}}], "invalid_request", "changes"),
        ([], "invalid_request", "variants"),
        (
            [{"name": "v", "changes": {"equipment.0.control.rpm": 80}}] * 2,
            "invalid_request",
            "more than once",
        ),
        (
            [{"name": f"v{i}", "changes": {"equipment.0.control.rpm": 80}} for i in range(5)],
            "invalid_request",
            "variants",
        ),
        (
            [{"name": "fast", "changes": {"equipment.0.control.rpm": 900}}],
            "invalid_scenario",
            "variant 'fast'",
        ),
        (
            [{"name": "v", "changes": {"equipment.3.control.rpm": 80}}],
            "invalid_scenario",
            "variant 'v'",
        ),
        (
            [{"name": "v", "changes": {"equipment.0.control.mode": "const_rop"}}],
            "invalid_scenario",
            "variant 'v'",
        ),
    ],
)
def test_a_comparison_that_cannot_be_run_is_refused(
    client: TestClient, variants: list[dict[str, Any]], code: str, words: str
) -> None:
    body = {"yaml": text_of(bench_raw(1, 1.0)), "variants": variants}
    response = client.post("/api/compare", json=body)
    assert response.status_code == 422
    found = detail(response)
    assert found["code"] == code
    text = found["message"] + " " + " ".join(f"{e['loc']} {e['msg']}" for e in found["errors"])
    assert words in text, text
    assert client.get("/api/compare").json()["comparisons"] == []


def test_the_error_of_a_variant_names_the_field(client: TestClient) -> None:
    variants = [VARIANTS[1], {"name": "fast", "changes": {"equipment.0.control.rpm": 900}}]
    response = client.post(
        "/api/compare", json={"yaml": text_of(bench_raw(1, 1.0)), "variants": variants}
    )
    errors = detail(response)["errors"]
    assert errors[0]["loc"] == "variants.1: equipment.0.control.rpm"
    assert "above the limit" in errors[0]["msg"]
    assert client.get("/api/compare/nothing").status_code == 404
    response = client.post("/api/compare", json={"yaml": "name: [", "variants": [VARIANTS[1]]})
    assert detail(response)["code"] == "invalid_scenario"


def test_changes_are_applied_by_dotted_path() -> None:
    raw = {"a": {"b": 1}, "list": [{"x": 1}, {"x": 2}]}
    out = compare.apply_changes(raw, {"a.b": 2, "a.c.d": [1], "list.1.x": 5, "new": "v"})
    assert out == {"a": {"b": 2, "c": {"d": [1]}}, "list": [{"x": 1}, {"x": 5}], "new": "v"}
    assert raw == {"a": {"b": 1}, "list": [{"x": 1}, {"x": 2}]}  # the input is left alone
    for path, words in (
        ("list.2.x", "no item 2"),
        ("list.x", "no item x"),
        ("a.b.c", "is a value"),
    ):
        with pytest.raises(ValueError, match=words):
            compare.apply_changes(raw, {path: 1})
