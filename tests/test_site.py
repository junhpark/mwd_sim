"""The site and the rig of a scenario as a screen draws them (docs/PHASE5.md, design 4)."""

from __future__ import annotations

import json

import numpy as np
import pytest
import yaml

from mwd_sim.config import Scenario, load_scenario
from mwd_sim.drilling.pattern import generate_holes
from mwd_sim.engine.session import ManualSession, _hole_list
from mwd_sim.report import site

from .conftest import SCENARIO_DIR, example

# Scenario, kind of site, kind of rig, method.
KINDS = [
    ("bench_rotary", "bench", "surface", "ROTARY"),
    ("bench_rotary_time", "bench", "surface", "ROTARY"),
    ("drift_percussive", "drift", "jumbo", "TH"),
    ("drift_percussive_time", "drift", "jumbo", "TH"),
    ("bench_dth_time", "bench", "surface", "DTH"),
    ("fan_longhole_time", "fan", "longhole", "TH"),
]


def scenario(name: str) -> Scenario:
    return load_scenario(SCENARIO_DIR / f"{name}.yaml")


@pytest.mark.parametrize(("name", "site_kind", "rig_kind", "method"), KINDS)
def test_the_site_and_the_rig_are_those_of_the_scenario(
    name: str, site_kind: str, rig_kind: str, method: str
) -> None:
    cfg = scenario(name)
    described = site.describe(cfg)
    assert described["site"]["kind"] == site_kind
    assert described["rig"]["kind"] == rig_kind
    assert described["rig"]["method"] == method
    holes = generate_holes(cfg.pattern, cfg.config_ids)
    shown = described["site"]["holes"]
    assert [hole["hole_id"] for hole in shown] == [hole.hole_id for hole in holes]
    for hole, row in zip(holes, shown, strict=True):
        assert row["collar_m"] == pytest.approx(hole.collar_m)
        assert row["direction"] == pytest.approx(hole.direction, abs=1e-6)
        assert row["length_m"] == pytest.approx(hole.length_m)
        assert row["theta_deg"] == pytest.approx(hole.theta_deg)
    rig = cfg.rig_configs()[0]
    assert described["rig"]["bit_diameter_m"] == pytest.approx(rig.bit_d_m)
    assert described["rig"]["rod_length_m"] == rig.actual.string.rod_length_m
    values = site.card_values(cfg)
    assert (values["site_kind"], values["rig_kind"], values["method"]) == (
        site_kind,
        rig_kind,
        method,
    )
    assert values["holes"] == len(holes)
    assert values["hole_length_m"] == [
        min(h.length_m for h in holes),
        max(h.length_m for h in holes),
    ]


def test_a_bench_has_its_top_at_the_collars_and_a_free_face_before_the_first_row() -> None:
    cfg = scenario("bench_dth_time")
    described = site.site(cfg)
    geometry = described["geometry"]
    collars = np.array([hole["collar_m"] for hole in described["holes"]])
    assert geometry["top_z_m"] == collars[:, 2].max()
    assert geometry["floor_z_m"] < geometry["top_z_m"]
    face = geometry["face"]
    assert face["normal"] == [0.0, -1.0, 0.0]
    assert face["point_m"][1] == pytest.approx(collars[:, 1].min() - cfg.pattern.burden_m)
    # Every hole is behind the face: in the rock.
    assert all((collars[:, 1] - face["point_m"][1]) > 0)


def test_a_drift_ends_at_the_face_that_the_collars_lie_on() -> None:
    described = site.site(scenario("drift_percussive_time"))
    geometry = described["geometry"]
    normal = np.array(geometry["face"]["normal"])
    point = np.array(geometry["face"]["point_m"])
    assert np.linalg.norm(normal) == pytest.approx(1.0)
    assert np.array(geometry["axis"]) == pytest.approx(-normal)
    across = np.array(geometry["across"])
    centre = np.array(geometry["centre_m"])
    for hole in described["holes"]:
        collar = np.array(hole["collar_m"])
        assert float((collar - point) @ normal) == pytest.approx(0.0, abs=1e-9)
        assert float(np.array(hole["direction"]) @ normal) < 0  # into the rock
        # The collars are inside the section of the opening.
        assert abs(float((collar - centre) @ across)) < geometry["width_m"] / 2
        assert geometry["floor_z_m"] < collar[2] < geometry["roof_z_m"]


def test_a_fan_starts_at_the_roof_of_a_drift_that_runs_across_its_plane() -> None:
    described = site.site(scenario("fan_longhole_time"))
    geometry = described["geometry"]
    pivot = np.array(geometry["pivot_m"])
    axis = np.array(geometry["axis"])
    assert geometry["roof_z_m"] == pivot[2]
    assert geometry["floor_z_m"] < pivot[2]
    assert axis[2] == 0.0 and np.linalg.norm(axis) == pytest.approx(1.0)
    for hole in described["holes"]:
        direction = np.array(hole["direction"])
        assert hole["collar_m"] == pytest.approx(pivot)
        assert float(direction @ axis) == pytest.approx(0.0, abs=1e-9)  # in the plane
        assert direction[2] > 0  # upward: in rock from the start


def test_a_fan_that_points_down_starts_at_the_floor() -> None:
    raw = yaml.safe_load((SCENARIO_DIR / "fan_longhole_time.yaml").read_text(encoding="utf-8"))
    raw["pattern"].update(collar_m=[9.0, 4.0, 11.0], angles_deg=[-30, 0, 30], lengths_m=[5, 5, 5])
    geometry = site.site(Scenario.model_validate(raw))["geometry"]
    assert geometry["floor_z_m"] == 11.0
    assert geometry["roof_z_m"] > 11.0


def hole_list(directions: list[tuple[float, float]], collars: list[list[float]]) -> Scenario:
    raw = yaml.safe_load((SCENARIO_DIR / "bench_rotary_time.yaml").read_text(encoding="utf-8"))
    raw["geology"]["grid"]["size_m"] = [20, 12, 16]
    raw["pattern"] = {
        "type": "hole_list",
        "holes": [
            {
                "hole_id": f"H{i + 1:03d}",
                "collar_m": collar,
                "theta_deg": theta,
                "az_deg": az,
                "length_m": 3.0,
            }
            for i, ((theta, az), collar) in enumerate(zip(directions, collars, strict=True))
        ],
    }
    return Scenario.model_validate(raw)


@pytest.mark.parametrize(
    ("directions", "collars", "kind"),
    [
        ([(0, 0), (10, 90)], [[5, 5, 16], [8, 5, 16]], "bench"),
        ([(90, 90), (85, 90)], [[2, 5, 8], [2, 7, 8]], "drift"),
        ([(150, 90), (180, 0), (150, 270)], [[9, 5, 8]] * 3, "fan"),
        ([(90, 90)], [[2, 5, 8]], "drift"),
        ([(0, 0)], [[5, 5, 16]], "bench"),
    ],
)
def test_a_list_of_holes_is_a_site_by_the_directions_of_its_holes(
    directions: list[tuple[float, float]], collars: list[list[float]], kind: str
) -> None:
    cfg = hole_list(directions, collars)
    described = site.describe(cfg)
    assert described["site"]["kind"] == kind
    assert described["rig"]["kind"] == site.RIG_KINDS[kind]


def test_a_fan_that_is_written_as_a_list_of_holes_is_still_a_fan() -> None:
    """A session may drill a fan as a hole list, and its saved scenario has that list."""
    cfg = scenario("fan_longhole_time")
    holes = generate_holes(cfg.pattern, cfg.config_ids)
    raw = cfg.model_dump(mode="json", by_alias=True, exclude_unset=True)
    listed = Scenario.model_validate(raw | {"pattern": _hole_list(holes)})
    assert listed.pattern.type == "hole_list"
    assert site.describe(listed)["site"]["kind"] == "fan"
    assert site.describe(listed)["rig"] == site.describe(cfg)["rig"]
    assert site.describe(listed)["site"]["geometry"] == site.describe(cfg)["site"]["geometry"]


def test_the_rods_of_a_rig() -> None:
    rig = site.describe(scenario("fan_longhole_time"))["rig"]
    assert rig["rod_length_m"] == 1.8
    assert rig["first_rod_length_m"] == 1.8
    assert rig["display"]["feed_length_m"] > rig["display"]["stroke_m"] == rig["rod_length_m"]
    assert rig["rod_change_s"] == scenario("fan_longhole_time").effects.rod_change.time_s > 0
    # A hole in one pass: no rod length, and the feed is longer than the longest hole.
    raw = yaml.safe_load((SCENARIO_DIR / "drift_percussive_time.yaml").read_text(encoding="utf-8"))
    raw["equipment"][0].pop("string", None)
    raw.pop("effects", None)
    single = site.describe(Scenario.model_validate(raw))["rig"]
    if single["rod_length_m"] is None:
        assert single["first_rod_length_m"] is None
        assert single["rod_change_s"] is None
        assert single["display"]["feed_length_m"] > single["display"]["stroke_m"] == 4.0


def test_the_marks_of_the_rock_are_the_truth_events_of_a_run() -> None:
    """Unit boundaries and voids along a hole, as the engine names them."""
    events = example("bench_rotary_time").truth["event_truth"]
    session = ManualSession(scenario("bench_rotary_time"), auto_next=False)
    session.next_hole()
    assert session.run is not None
    plan = session.run.plan
    rock = plan.rock
    marks = site.rock_marks(plan.dz_m, rock.unit_id, rock.is_void, session.grid.unit_names)
    mine = events[(events.hole_id == "H001") & events.type.isin(["unit_boundary", "void"])]
    mine = mine.sort_values("md_start_m")
    assert [mark["type"] for mark in marks] == list(mine.type)
    assert [mark["type"] for mark in marks] == ["unit_boundary", "void", "unit_boundary"]
    assert [mark["md_m"] for mark in marks] == pytest.approx(list(mine.md_start_m))
    assert [mark.get("cause") for mark in marks if mark["type"] == "unit_boundary"] == list(
        mine.cause[mine.type == "unit_boundary"]
    )
    void = next(mark for mark in marks if mark["type"] == "void")
    assert void["md_end_m"] == pytest.approx(float(mine.md_end_m[mine.type == "void"].iloc[0]))


def test_the_fixture_of_the_screen_is_what_the_server_describes() -> None:
    """The unit tests and the model view of the screen (web/src/rig) read the sites and
    rigs of the examples from a file; it is what ``describe`` gives."""
    fixture = json.loads(
        (SCENARIO_DIR.parent / "web/src/rig/samples.json").read_text(encoding="utf-8")
    )
    names = {
        "bench": "bench_rotary_time",
        "drift": "drift_percussive_time",
        "fan": "fan_longhole_time",
        "dth": "bench_dth_time",
    }
    assert set(fixture) == set(names)
    for key, name in names.items():
        assert fixture[key] == json.loads(json.dumps(site.describe(scenario(name)))), name
