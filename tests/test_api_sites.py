"""The site cards over the API (docs/PHASE5.md, designs 2 and 6)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mwd_sim.api import create_app
from mwd_sim.catalog import CATALOG_FILE, load_catalog
from mwd_sim.store import Workspace

from .api_helpers import detail
from .conftest import SCENARIO_DIR
from .test_api_sessions import TRUTH_WORDS


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(Workspace(tmp_path / "ws", scenario_dirs=[SCENARIO_DIR])))


def test_the_cards_come_with_what_their_scenarios_say(client: TestClient) -> None:
    response = client.get("/api/sites")
    assert response.status_code == 200, response.text
    data = response.json()
    catalog = load_catalog(SCENARIO_DIR)
    assert [card["id"] for card in data["sites"]] == [card.id for card in catalog.sites]
    by_id = {card["id"]: card for card in data["sites"]}
    for card in catalog.sites:
        sent = by_id[card.id]
        assert (sent["title"], sent["summary"], sent["watch"], sent["speed"]) == (
            card.title,
            card.summary,
            card.watch,
            card.speed,
        )
        assert sent["problem"] is None and sent["scenario"] == sent["values"]["name"]
    values = {card_id: card["values"] for card_id, card in by_id.items()}
    assert [
        (v["site_kind"], v["rig_kind"], v["method"], v["holes"], v["hole_length_m"])
        for v in values.values()
    ] == [
        ("bench", "surface", "ROTARY", 2, [15.0, 15.0]),
        ("drift", "jumbo", "TH", 6, [4.0, 4.0]),
        ("bench", "surface", "DTH", 3, [8.0, 8.0]),
        ("fan", "longhole", "TH", 5, [6.0, 7.5]),
    ]
    assert data["scenarios"] == []
    # A card says nothing of the rock but its own words.
    text = json.dumps(
        [{k: v for k, v in card.items() if k not in ("summary", "watch")} for card in data["sites"]]
    )
    assert not [word for word in TRUTH_WORDS if word in text]


def test_scenarios_of_the_workspace_that_a_session_can_drill(client: TestClient) -> None:
    time_domain = (SCENARIO_DIR / "bench_dth_time.yaml").read_text(encoding="utf-8")
    quasi_static = (SCENARIO_DIR / "bench_rotary.yaml").read_text(encoding="utf-8")
    assert client.put("/api/presets/my_bench", json={"yaml": time_domain}).status_code == 200
    assert client.put("/api/presets/my_static", json={"yaml": quasi_static}).status_code == 200
    own = client.get("/api/sites").json()["scenarios"]
    assert [scenario["name"] for scenario in own] == ["my_bench"]
    assert own[0]["values"]["method"] == "DTH" and own[0]["values"]["holes"] == 3


def test_a_card_without_a_usable_scenario_says_why(tmp_path: Path) -> None:
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    shutil.copy(SCENARIO_DIR / "bench_rotary.yaml", scenarios / "bench_rotary.yaml")
    (scenarios / "broken.yaml").write_text("name: broken\n", encoding="utf-8")
    (scenarios / CATALOG_FILE).write_text(
        "sites:\n"
        "  - {id: gone, scenario: gone.yaml, title: A, summary: a}\n"
        "  - {id: static, scenario: bench_rotary.yaml, title: B, summary: b}\n"
        "  - {id: broken, scenario: broken.yaml, title: C, summary: c}\n",
        encoding="utf-8",
    )
    client = TestClient(create_app(Workspace(tmp_path / "ws", scenario_dirs=[scenarios])))
    cards = {card["id"]: card for card in client.get("/api/sites").json()["sites"]}
    assert "no scenario file gone.yaml" in cards["gone"]["problem"]
    assert cards["gone"]["values"] is None
    assert "time_domain" in cards["static"]["problem"]
    assert cards["static"]["values"]["holes"] == 96  # it is read, but cannot be drilled
    assert cards["broken"]["problem"].startswith("broken.yaml: ")
    for card_id in cards:
        error = detail(client.post("/api/sessions", json={"site": card_id}))
        assert error["code"] == "invalid_scenario" and error["message"] == cards[card_id]["problem"]

    (scenarios / CATALOG_FILE).write_text("sites:\n  - {id: x}\n", encoding="utf-8")
    error = detail(client.get("/api/sites"))
    assert error["code"] == "invalid_catalog" and "sites.0.scenario" in error["message"]
