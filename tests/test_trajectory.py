"""Trajectories (docs/PHYSICS.md §12, eq. T2): minimum curvature, deviation of the true
path, measured surveys and the fan pattern. Both engines share them (docs/PHASE3.md,
work item 11)."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from mwd_sim.config import DeviationConfig, FanPattern, MeasuredSurveyConfig, Scenario
from mwd_sim.conventions import tangent
from mwd_sim.drilling.pattern import Hole, fan_directions, generate_holes
from mwd_sim.engine import run_scenario
from mwd_sim.trajectory import curvature as cv
from mwd_sim.trajectory.deviation import (
    measured_trajectory,
    perpendicular_basis,
    rotate,
    stations,
    true_trajectory,
)

from .conftest import KIT_ROTARY, KIT_TOP_HAMMER, kit_raw
from .test_time_domain import hole, time_raw

# ------------------------------------------------------------- minimum curvature


def test_reference_value_t2() -> None:
    """docs/PHYSICS.md §13, T2: an angle error of 1 degree over 50 m is about 0.87 m."""
    md = np.array([0.0, 50.0])
    plan = cv.station_positions(np.zeros(3), md, cv.tangents([0.0, 0.0], [0.0, 0.0]))
    off = cv.station_positions(np.zeros(3), md, cv.tangents([1.0, 1.0], [0.0, 0.0]))
    lateral = np.linalg.norm((off - plan)[-1, :2])
    assert lateral == pytest.approx(50.0 * np.sin(np.radians(1.0)))
    assert lateral == pytest.approx(0.87, abs=0.005)


def test_a_small_bend_is_the_mean_tangent_times_the_distance() -> None:
    t1 = cv.tangents(10.0, 30.0)
    for bend_deg in (0.0, 1e-9, 1e-7):
        t2 = cv.tangents(10.0 + bend_deg, 30.0)
        step = cv.min_curvature_step(np.array(7.0), t1, t2)
        assert step == pytest.approx(7.0 * (t1 + t2) / 2.0, rel=1e-12)
    # No jump where the formula changes: a small but finite bend.
    t2 = cv.tangents(10.0 + 1e-4, 30.0)
    assert cv.min_curvature_step(np.array(7.0), t1, t2) == pytest.approx(
        7.0 * (t1 + t2) / 2.0, rel=1e-9
    )


def test_a_quarter_circle() -> None:
    """From straight down to horizontal east over a quarter circle of radius R."""
    radius = 10.0
    arc = radius * np.pi / 2.0
    step = cv.min_curvature_step(np.array(arc), cv.tangents(0.0, 90.0), cv.tangents(90.0, 90.0))
    assert step == pytest.approx([radius, 0.0, -radius])
    assert np.degrees(cv.bend_angle_rad(cv.tangents(0.0, 0.0), cv.tangents(90.0, 90.0))) == (
        pytest.approx(90.0)
    )


def test_tangents_and_angles_are_inverse() -> None:
    theta = np.array([0.0, 5.0, 45.0, 90.0, 135.0, 180.0])
    az = np.array([0.0, 350.0, 123.0, 270.0, 10.0, 0.0])
    t = cv.tangents(theta, az)
    assert np.linalg.norm(t, axis=1) == pytest.approx(1.0)
    assert t[2] == pytest.approx(tangent(45.0, 123.0))
    back_theta, back_az = cv.angles_deg(t)
    assert back_theta == pytest.approx(theta, abs=1e-9)
    assert back_az[1:5] == pytest.approx(az[1:5], abs=1e-9)
    assert back_az[0] == back_az[5] == 0.0  # a vertical hole has no azimuth


def test_points_of_a_trajectory_lie_on_its_arcs() -> None:
    md = np.array([0.0, 10.0, 20.0])
    path = cv.Trajectory.from_stations((1.0, 2.0, 3.0), md, cv.tangents([0, 30, 30], [90, 90, 90]))
    assert path.points(md) == pytest.approx(path.xyz_m)
    assert path.tangent_at(md) == pytest.approx(path.tangent)
    # Inside the first segment: a circle of radius 10 m / (30 degrees in radians).
    radius = 10.0 / np.radians(30.0)
    angle = np.radians(15.0)
    middle = path.points(np.array([5.0]))[0]
    assert middle == pytest.approx(
        [1.0 + radius * (1 - np.cos(angle)), 2.0, 3.0 - radius * np.sin(angle)]
    )
    assert cv.angles_deg(path.tangent_at(np.array([5.0])))[0] == pytest.approx(15.0)
    # The second segment is straight.
    assert path.points(np.array([15.0]))[0] == pytest.approx(0.5 * (path.xyz_m[1] + path.xyz_m[2]))
    # Many small steps add up to the same path.
    fine = np.linspace(0.0, 20.0, 2001)
    steps = cv.station_positions(path.xyz_m[0], fine, path.tangent_at(fine))
    assert steps[-1] == pytest.approx(path.xyz_m[-1], abs=1e-9)


# --------------------------------------------------------------------- deviation


def plan_hole(theta_deg: float = 0.0, az_deg: float = 0.0, length_m: float = 50.0) -> Hole:
    d = tangent(theta_deg, az_deg)
    return Hole("H001", 0, 0, 0, (0.0, 0.0, 0.0), (d[0], d[1], d[2]), length_m, theta_deg,
                az_deg, "R1", 0)  # fmt: skip


def test_rotate_turns_by_the_given_angle() -> None:
    for theta in (0.0, 20.0, 90.0, 150.0):
        d = tangent(theta, 40.0)
        e1, e2 = perpendicular_basis(d)
        assert (e1 @ d, e2 @ d, e1 @ e2) == pytest.approx((0.0, 0.0, 0.0), abs=1e-12)
        assert np.cross(e1, e2) == pytest.approx(d)
        angle = np.radians(1.0)
        turned = rotate(d, np.array([[angle, 0.0], [0.0, angle], [0.0, 0.0]]))
        assert np.linalg.norm(turned, axis=1) == pytest.approx(1.0)
        assert turned[0] @ d == pytest.approx(np.cos(angle))
        assert turned[0] @ e1 == pytest.approx(np.sin(angle))
        assert turned[1] @ e2 == pytest.approx(np.sin(angle))
        assert turned[2] == pytest.approx(d)


def test_stations_end_at_the_toe() -> None:
    assert stations(10.0, 3.0) == pytest.approx([0.0, 3.0, 6.0, 9.0, 10.0])
    assert stations(9.0, 3.0) == pytest.approx([0.0, 3.0, 6.0, 9.0])
    assert stations(2.0, 3.0) == pytest.approx([0.0, 2.0])


def test_the_true_path_is_a_collar_error_plus_a_bend() -> None:
    cfg = DeviationConfig(enabled=True, collar_sigma_deg=1.0, bend_sigma_deg_per_m=0.0)
    paths = [true_trajectory(plan_hole(), cfg, np.random.default_rng(s)) for s in range(400)]
    # Without a bend the hole is straight: the toe is off by 50 m times the error.
    angle = np.array([cv.bend_angle_rad(p.tangent[0], np.array([0, 0, -1.0])) for p in paths])
    toe = np.array([np.linalg.norm(p.xyz_m[-1, :2]) for p in paths])
    assert toe == pytest.approx(50.0 * np.sin(angle))
    assert all(np.ptp(p.tangent, axis=0).max() < 1e-12 for p in paths)
    # Two normal components of 1 degree each: the mean square angle is 2 square degrees.
    assert np.degrees(np.sqrt(np.mean(angle**2))) == pytest.approx(np.sqrt(2.0), rel=0.1)
    # A bend alone: the direction turns at a constant rate from the plan direction.
    cfg = DeviationConfig(enabled=True, collar_sigma_deg=0.0, bend_sigma_deg_per_m=0.05)
    path = true_trajectory(plan_hole(), cfg, np.random.default_rng(1))
    assert path.tangent[0] == pytest.approx([0.0, 0.0, -1.0])
    turn = cv.bend_angle_rad(path.tangent[:-1], path.tangent[1:])
    assert turn == pytest.approx(turn[0], rel=1e-6)
    assert path.md_m[-1] == 50.0
    # The same seed gives the same path.
    again = true_trajectory(plan_hole(), cfg, np.random.default_rng(1))
    assert np.array_equal(path.xyz_m, again.xyz_m)


def test_a_measured_survey_reads_the_true_direction_with_an_error() -> None:
    deviation = DeviationConfig(enabled=True, collar_sigma_deg=1.0, bend_sigma_deg_per_m=0.05)
    planned = plan_hole(theta_deg=20.0, az_deg=130.0)
    true_path = true_trajectory(planned, deviation, np.random.default_rng(3))
    exact = MeasuredSurveyConfig(enabled=True, station_m=5.0, sigma_deg=0.0)
    survey = measured_trajectory(planned, true_path, exact, np.random.default_rng(4))
    assert survey.md_m == pytest.approx(np.arange(0.0, 50.1, 5.0))
    assert survey.tangent == pytest.approx(true_path.tangent_at(survey.md_m))
    # The true path bends at a constant rate, so arcs through its stations are exact.
    assert survey.xyz_m[-1] == pytest.approx(true_path.xyz_m[-1], abs=1e-6)
    noisy = MeasuredSurveyConfig(enabled=True, station_m=5.0, sigma_deg=0.5)
    survey = measured_trajectory(planned, true_path, noisy, np.random.default_rng(4))
    error = np.degrees(cv.bend_angle_rad(survey.tangent, true_path.tangent_at(survey.md_m)))
    assert 0.1 < error.mean() < 1.5
    assert survey.xyz_m[0] == pytest.approx(planned.collar_m)  # the collar is known
    # Without a true path the survey reads the plan.
    survey = measured_trajectory(planned, None, exact, np.random.default_rng(4))
    assert survey.xyz_m[-1] == pytest.approx(planned.toe_m)


# --------------------------------------------------------------------------- fan


def fan(**values: Any) -> FanPattern:
    return FanPattern(
        **{"type": "fan", "collar_m": (5.0, 5.0, 2.0), "hole_length_m": 3.0, **values}
    )


def test_fan_directions_lie_in_one_plane() -> None:
    angles = [-60.0, -30.0, 0.0, 45.0, 90.0, 135.0, 180.0]
    for az, tilt in ((90.0, 0.0), (30.0, 0.0), (120.0, 20.0), (0.0, -35.0)):
        pattern = fan(plane_az_deg=az, plane_tilt_deg=tilt, angles_deg=angles)
        d = fan_directions(pattern)
        assert np.linalg.norm(d, axis=1) == pytest.approx(1.0)
        normal = np.cross(d[2], d[4])  # the directions at 0 and 90 degrees span the plane
        assert d @ normal == pytest.approx(0.0, abs=1e-12)
        # The angle between neighbours is the difference of their angles.
        between = np.degrees(cv.bend_angle_rad(d[:-1], d[1:]))
        assert between == pytest.approx(np.diff(angles))
        # The hole at 90 degrees runs horizontally along the plane azimuth.
        assert d[4] == pytest.approx(tangent(90.0, az), abs=1e-12)
        # The tilt leans the plane from the vertical.
        assert np.degrees(np.arcsin(abs(normal @ [0.0, 0.0, 1.0]))) == pytest.approx(abs(tilt))


def test_fan_holes_follow_the_angle_convention() -> None:
    pattern = fan(plane_az_deg=90.0, angles_deg=[0.0, 45.0, 90.0, 180.0, -45.0])
    holes = generate_holes(pattern, ["A", "B"])
    assert [h.hole_id for h in holes] == ["H001", "H002", "H003", "H004", "H005"]
    assert [h.theta_deg for h in holes] == pytest.approx([0.0, 45.0, 90.0, 180.0, 45.0])
    assert [h.az_deg for h in holes[1:3]] == pytest.approx([90.0, 90.0])
    assert holes[4].az_deg == pytest.approx(270.0)  # the other side of the plane
    assert {h.collar_m for h in holes} == {(5.0, 5.0, 2.0)}
    assert [h.config_id for h in holes] == ["A", "B", "A", "B", "A"]
    assert [h.order for h in holes] == [0, 0, 1, 1, 2]
    for h in holes:
        assert np.asarray(h.direction) == pytest.approx(tangent(h.theta_deg, h.az_deg), abs=1e-12)
    # Lengths per hole.
    pattern = fan(hole_length_m=None, lengths_m=[1.0, 2.0], angles_deg=[10.0, 20.0])
    assert [h.length_m for h in generate_holes(pattern, ["A"])] == [1.0, 2.0]
    with pytest.raises(ValidationError, match="one length per angle"):
        fan(hole_length_m=None, lengths_m=[1.0], angles_deg=[10.0, 20.0])
    with pytest.raises(ValidationError, match="either hole_length_m or lengths_m"):
        fan(lengths_m=[1.0, 2.0], angles_deg=[10.0, 20.0])


# ----------------------------------------------------------------------- engines

DEVIATION = {"enabled": True, "collar_sigma_deg": 1.0, "bend_sigma_deg_per_m": 0.05}
SURVEY = {"measured": {"enabled": True, "station_m": 1.0, "sigma_deg": 0.1}}


def deviated(engine: str, deviation: bool, survey: bool, length_m: float = 3.0) -> dict[str, Any]:
    if engine == "time_domain":
        raw = time_raw(KIT_TOP_HAMMER, length_m)
    else:
        raw = kit_raw(equipment=[copy.deepcopy(KIT_ROTARY)], pattern=hole(length_m))
    if deviation:
        raw["effects"]["deviation"] = DEVIATION
    if survey:
        raw["survey"] = SURVEY
    return raw


@pytest.mark.parametrize("engine", ["quasi_static", "time_domain"])
def test_deviation_moves_the_true_path_off_the_plan(engine: str) -> None:
    plain = run_scenario(Scenario.model_validate(deviated(engine, False, False)))
    bent = run_scenario(Scenario.model_validate(deviated(engine, True, False)))
    assert "survey_truth" not in plain.truth
    true = bent.truth["survey_truth"]
    assert list(true.columns) == [c for c in bent.log["survey"].columns if c != "version"]
    assert true["md_m"].tolist() == [0.0, 1.0, 2.0, 3.0]
    plan = bent.log["survey"]
    assert set(plan["version"]) == {"plan"}
    toe_plan = plan[plan["md_m"] == 3.0][["e_m", "n_m", "u_m"]].to_numpy()[0]
    toe_true = true[true["md_m"] == 3.0][["e_m", "n_m", "u_m"]].to_numpy()[0]
    off = np.linalg.norm(toe_true - toe_plan)
    assert 1e-3 < off < 0.5
    assert true["theta_deg"].iloc[0] > 0.0  # the collar direction is off the vertical
    assert true["sigma_deg"].isna().all()
    # Without a survey the measured data stay on the plan: the same coordinates.
    columns = ["e_m", "n_m", "u_m"]
    assert bent.interval[columns].equals(plain.interval[columns])
    hole_bent = bent.holes[0]
    assert hole_bent.true_path is not None and hole_bent.log_path is None
    assert plain.holes[0].true_path is None
    md = np.array([1.5])
    assert not np.allclose(hole_bent.rock_points(md), hole_bent.points(md))
    assert hole_bent.log_points(md) == pytest.approx(hole_bent.points(md))


@pytest.mark.parametrize("engine", ["quasi_static", "time_domain"])
def test_a_measured_survey_places_the_measured_data(engine: str) -> None:
    result = run_scenario(Scenario.model_validate(deviated(engine, True, True)))
    survey = result.log["survey"]
    assert list(survey["version"].unique()) == ["plan", "measured"]
    measured = survey[survey["version"] == "measured"]
    assert measured["md_m"].tolist() == [0.0, 1.0, 2.0, 3.0]
    assert (measured["sigma_deg"] == 0.1).all()
    assert survey[survey["version"] == "plan"]["sigma_deg"].isna().all()
    # The interval coordinates lie on the measured path, close to the true one.
    planned = result.holes[0]
    interval = result.interval
    mid = 0.5 * (interval["from_md_m"] + interval["to_md_m"]).to_numpy()
    xyz = interval[["e_m", "n_m", "u_m"]].to_numpy()
    assert xyz == pytest.approx(planned.log_points(mid))
    to_true = np.linalg.norm(xyz - planned.rock_points(mid), axis=1)
    to_plan = np.linalg.norm(xyz - planned.points(mid), axis=1)
    assert to_true.max() < 0.02
    assert to_plan.max() > 2 * to_true.max()
    # The true path is on the truth side only.
    true = result.truth["survey_truth"]
    assert not np.allclose(
        true[["e_m", "n_m", "u_m"]].to_numpy(), measured[["e_m", "n_m", "u_m"]].to_numpy()
    )


def test_the_rock_is_sampled_along_the_true_path() -> None:
    """A dipping boundary is met at another depth by a hole that drifts sideways."""
    raw = kit_raw(equipment=[copy.deepcopy(KIT_ROTARY)], pattern=hole(3.0))
    raw["geology"]["units"]["other"] = {**raw["geology"]["units"]["rock"], "ucs_mean_mpa": 200}
    raw["geology"]["layering"] = {
        "ref_point_m": list(raw["pattern"]["holes"][0]["collar_m"][:2]),
        "dip_deg": 60.0,
        "dip_dir_deg": 90.0,
        "sequence": [{"unit": "rock", "thickness_m": 0.75}, {"unit": "other"}],
    }
    raw["geology"]["grid"] = {
        "origin_m": [9, 9, 16],
        "size_m": [3, 3, 4],
        "cell_m": [0.05, 0.5, 0.05],
    }

    def boundary_md(result: Any) -> float:
        events = result.truth["event_truth"]
        return float(events[events["type"] == "unit_boundary"]["md_start_m"].iloc[0])

    straight = run_scenario(Scenario.model_validate(raw))
    raw["effects"]["deviation"] = {
        "enabled": True, "collar_sigma_deg": 3.0, "bend_sigma_deg_per_m": 0.0,
    }  # fmt: skip
    bent = run_scenario(Scenario.model_validate(raw))
    assert boundary_md(bent) != boundary_md(straight)
    # The depth at which the true path meets the plane of the boundary.
    planned = bent.holes[0]
    md = np.linspace(0.0, 3.0, 3001)
    xyz = planned.rock_points(md)
    collar = np.asarray(planned.collar_m)
    # The boundary lies 0.75 m below the collar and dips 60 degrees to the east.
    depth = collar[2] - xyz[:, 2]
    below = depth - (xyz[:, 0] - collar[0]) * np.tan(np.radians(60.0))
    crossing = float(md[np.argmax(below >= 0.75)])
    assert boundary_md(bent) == pytest.approx(crossing, abs=0.06)  # one grid cell
    assert boundary_md(straight) == pytest.approx(0.75, abs=0.06)
    assert abs(crossing - 0.75) > 0.1
    # The measured coordinates stay on the plan.
    assert bent.interval[["e_m", "n_m"]].nunique().tolist() == [1, 1]


def test_paths_do_not_touch_the_other_random_streams() -> None:
    """Deviation and survey have their own streams: commands and sensor noise of a
    hole are the same with and without them."""
    raw = deviated("time_domain", False, False, length_m=0.6)
    raw["effects"]["sensor_noise"] = {"enabled": True}
    raw["effects"]["control_variation"] = {"enabled": True}
    plain = run_scenario(Scenario.model_validate(raw))
    raw["effects"]["deviation"] = DEVIATION
    raw["survey"] = SURVEY
    bent = run_scenario(Scenario.model_validate(raw))
    for name in ("p_feed_A", "rpm", "p_perc"):
        assert bent.log["sample"][name].equals(plain.log["sample"][name]), name


def test_a_true_path_that_leaves_the_grid_is_an_error() -> None:
    raw = deviated("quasi_static", True, False)
    raw["effects"]["deviation"] = {"enabled": True, "collar_sigma_deg": 80.0}
    raw["pattern"]["holes"][0]["length_m"] = 3.0
    grid = raw["geology"]["grid"]
    low, top = grid["origin_m"], grid["origin_m"][2] + grid["size_m"][2]
    raw["pattern"]["holes"][0]["collar_m"] = [low[0] + 0.01, low[1] + 0.01, top]
    with pytest.raises(ValueError, match="true toe of hole H001 .* is outside the rock grid"):
        for seed in range(20):
            raw["seeds"] = {"geology": 1, "operation": seed, "sensor": 1}
            run_scenario(Scenario.model_validate(raw))


def test_a_fan_runs_in_both_engines() -> None:
    for engine in ("quasi_static", "time_domain"):
        raw = deviated(engine, False, False)
        collar = raw["pattern"]["holes"][0]["collar_m"]
        raw["pattern"] = {
            "type": "fan",
            "collar_m": collar,
            "plane_az_deg": 90.0,
            "angles_deg": [-30.0, 0.0, 30.0],
            "hole_length_m": 0.6,
        }
        result = run_scenario(Scenario.model_validate(raw))
        holes = result.log["hole"]
        assert holes["plan_theta_deg"].tolist() == pytest.approx([30.0, 0.0, 30.0])
        assert holes["plan_az_deg"].tolist() == pytest.approx([270.0, 0.0, 90.0])
        assert (holes["end_reason"] == "planned_depth").all()
        toes = result.log["survey"].query("md_m > 0")[["e_m", "n_m", "u_m"]].to_numpy()
        assert np.ptp(toes[:, 1]) == pytest.approx(0.0, abs=1e-12)  # all in the plane n = const
