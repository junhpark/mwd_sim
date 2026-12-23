"""The catalog of sites (docs/PHASE5.md, design 2): the words of the cards agree with
what their scenarios make."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mwd_sim.catalog import (
    CARD_SPEEDS,
    CATALOG_FILE,
    CatalogError,
    find_cards,
    load_catalog,
    scenario_files,
)
from mwd_sim.config import Scenario, load_scenario
from mwd_sim.engine.session import ManualSession
from mwd_sim.equipment.rig_config import setting_window
from mwd_sim.report import site
from mwd_sim.store import Workspace

from .conftest import SCENARIO_DIR, example

CARDS = ("bench_rotary", "drift_percussive", "bench_dth", "fan_longhole")
MAX_HOLES = 6
MAX_HOLE_WALL_S = 180.0  # a hole is done within three minutes at the speed of its card


def card_scenario(card_id: str) -> tuple[str, Scenario]:
    card = load_catalog(SCENARIO_DIR).site(card_id)
    assert card is not None
    return Path(card.scenario).stem, load_scenario(SCENARIO_DIR / card.scenario)


def test_the_catalog_has_the_four_cards() -> None:
    catalog = load_catalog(SCENARIO_DIR)
    assert tuple(card.id for card in catalog.sites) == CARDS
    kinds = []
    for card in catalog.sites:
        assert card.speed in CARD_SPEEDS
        assert card.title and card.summary and card.watch
        cfg = load_scenario(SCENARIO_DIR / card.scenario)
        # What a session needs: the time-domain engine and one configuration.
        assert cfg.engine.time_domain and len(cfg.equipment) == 1
        values = site.card_values(cfg)
        assert values["holes"] <= MAX_HOLES
        kinds.append((values["site_kind"], values["method"]))
    assert kinds == [("bench", "ROTARY"), ("drift", "TH"), ("bench", "DTH"), ("fan", "TH")]


def test_the_catalog_is_not_a_scenario(tmp_path: Path) -> None:
    names = [path.name for path in scenario_files(SCENARIO_DIR)]
    assert CATALOG_FILE not in names
    assert "bench_dth_time.yaml" in names and "fan_longhole_time.yaml" in names
    presets = Workspace(tmp_path, scenario_dirs=[SCENARIO_DIR]).presets()
    assert "catalog" not in [preset["name"] for preset in presets]


@pytest.mark.parametrize("card_id", CARDS)
def test_the_setpoints_of_a_card_are_inside_the_limits(card_id: str) -> None:
    """Building the configuration checks the setpoints (``mwd-sim equipment
    --scenario``); what a session starts from is inside the operating limits."""
    _, cfg = card_scenario(card_id)
    rig = cfg.rig_configs()[0]  # raises if a setpoint is outside its limit region
    session = ManualSession(cfg, auto_next=False)
    assert session.limits() == setting_window(rig)
    low, high = session.limits()["omega_rad_s"]
    assert low <= rig.control["rot_speed_rad_s"] <= high


@pytest.mark.parametrize("card_id", CARDS)
def test_the_words_of_a_card_agree_with_its_scenario(card_id: str) -> None:
    name, cfg = card_scenario(card_id)
    card = load_catalog(SCENARIO_DIR).site(card_id)
    assert card is not None
    values = site.card_values(cfg)
    result = example(name)
    measured = result.log["event"]
    truth = result.truth["event_truth"]
    words = " ".join([card.summary, *card.watch])

    # The number of holes and their lengths.
    count = re.search(r"공 (\d+)개", card.summary)
    assert count is not None and int(count.group(1)) == values["holes"]
    lengths = [float(v) for v in re.findall(r"(\d+(?:\.\d+)?) m (?:수직공|수평공)", card.summary)]
    span = re.search(r"\((\d+(?:\.\d+)?)~(\d+(?:\.\d+)?) m\)", card.summary)
    if span is not None:
        assert [float(span.group(1)), float(span.group(2))] == values["hole_length_m"]
    else:
        assert lengths == [values["hole_length_m"][0]] == [values["hole_length_m"][1]]
    if "수직공" in card.summary:
        assert values["site_kind"] == "bench"
    if "수평공" in card.summary:
        assert values["site_kind"] == "drift"
    if "부채꼴" in card.summary:
        assert values["site_kind"] == "fan"

    # What the words name is in the tables of the run.
    types = set(truth.type)
    assert "unit_boundary" in types  # every card speaks of a change of rock
    if "공동" in words:
        assert "void" in types
        first = truth[truth.type == "void"]
        assert set(first.hole_id) == {"H001"}  # "the first hole"
    else:
        assert "void" not in types
    if "유량이 줄어든다" in words:
        drop = truth[truth.type == "supply_drop"]
        assert list(drop.hole_id) == ["H002"]  # "the second hole"
        assert float(drop.md_start_m.iloc[0]) == pytest.approx(4.0, abs=0.05)  # "from 4 m"
    else:
        assert "supply_drop" not in types
    if "파쇄대" in words:
        rock = result.truth["interval_truth"]
        zone = rock[rock.fracture_index > 0.5]
        assert set(zone.hole_id) == set(rock.hole_id)  # every hole passes it
        assert zone.from_md_m.min() > 1.0 and zone.to_md_m.max() < 2.0  # "near 1.5 m"
    changes = measured[measured.type == "rod_change"].groupby("hole_id").size()
    if "잇는다" in words:
        assert len(changes) == values["holes"]  # in every hole
        if "한 번" in words:
            assert set(changes) == {1}
        if "서너 번" in words:
            assert set(changes) == {3, 4}
    else:
        assert changes.empty
    if "공마다 다르다" in words or "윗줄과 아랫줄에서 다르다" in words:
        first_boundary = truth[truth.type == "unit_boundary"].groupby("hole_id").md_start_m.min()
        assert first_boundary.max() - first_boundary.min() > 0.3


@pytest.mark.parametrize("card_id", CARDS)
def test_a_hole_is_done_within_three_minutes_at_the_speed_of_its_card(card_id: str) -> None:
    name, cfg = card_scenario(card_id)
    card = load_catalog(SCENARIO_DIR).site(card_id)
    assert card is not None
    result = example(name)
    sample = result.log["sample"]
    seconds = sample.groupby("hole_id").t_s.agg(lambda t: float(t.max() - t.min()))
    assert seconds.max() / card.speed < MAX_HOLE_WALL_S, seconds.to_dict()
    # Every hole reaches its length, and a hole is longer than a rod: a rod is added.
    hole = result.log["hole"]
    assert list(hole.end_reason.unique()) == ["planned_depth"]
    rod = cfg.rig_configs()[0].actual.string.rod_length_m
    if card_id != "drift_percussive":
        assert rod is not None and site.card_values(cfg)["hole_length_m"][0] > rod


def test_cards_of_several_directories_and_a_catalog_with_a_mistake(tmp_path: Path) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    (first / CATALOG_FILE).write_text(
        "sites:\n  - {id: one, scenario: x.yaml, title: A, summary: a}\n", encoding="utf-8"
    )
    (second / CATALOG_FILE).write_text(
        "sites:\n"
        "  - {id: one, scenario: y.yaml, title: hidden, summary: b}\n"
        "  - {id: two, scenario: z.yaml, title: B, summary: b, speed: 60}\n",
        encoding="utf-8",
    )
    cards = find_cards([first, second, tmp_path / "none"])
    assert [(card.id, card.title, path.name) for card, path in cards] == [
        ("one", "A", "x.yaml"),
        ("two", "B", "z.yaml"),
    ]
    assert load_catalog(tmp_path / "none").sites == []
    for text, where in [
        ("sites:\n  - {id: one, scenario: x.yaml, title: A, summary: a, speed: 7}\n", "speed"),
        ("sites:\n  - {id: one, scenario: ../x.yaml, title: A, summary: a}\n", "scenario"),
        ("sites:\n  - {id: one, scenario: x.yaml, title: A}\n", "summary"),
        ("sites:\n  - {id: one, scenario: catalog.yaml, title: A, summary: a}\n", "scenario"),
        (
            "sites:\n"
            "  - {id: one, scenario: x.yaml, title: A, summary: a}\n"
            "  - {id: one, scenario: y.yaml, title: A, summary: a}\n",
            "duplicate id",
        ),
        ("sites: [", "catalog.yaml"),
    ]:
        (first / CATALOG_FILE).write_text(text, encoding="utf-8")
        with pytest.raises(CatalogError, match=where):
            load_catalog(first)
