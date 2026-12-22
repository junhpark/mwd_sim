"""Finite joint planes, thin layers and openings (docs/PHASE3.md, work item 9;
docs/PHYSICS.md §10, eqs. G3 and G4)."""

from __future__ import annotations

from math import cos, inf, radians, sin
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from mwd_sim.config import Scenario
from mwd_sim.contract.check import check_log
from mwd_sim.geology import joints as jt
from mwd_sim.geology.features import plane_normal

from .conftest import KIT_TOP_HAMMER
from .test_time_domain import KEY, run, time_raw

DOWN = (0.0, 0.0, -1.0)


def disc(dip_deg: float = 0.0, radius_m: float = 1.0, **kwargs: Any) -> jt.Plane:
    normal = tuple(float(v) for v in plane_normal(0.0, dip_deg))
    values = {"thickness_m": 0.1, **kwargs}
    return jt.Plane("J001", "joint", (0.0, 0.0, -5.0), normal, radius_m, **values)  # type: ignore[arg-type]


def path(start: tuple[float, float, float], tangent: tuple[float, float, float], length: float):
    xyz = np.array([start, tuple(a + length * b for a, b in zip(start, tangent, strict=True))])
    return np.array([0.0, length]), xyz


# ---------------------------------------------------------------------- geometry


def test_crossing_distance_is_equation_g3() -> None:
    normal = (0.0, 0.0, 1.0)
    assert jt.crossing_distance_m(normal, (0, 0, -5), (0, 0, 0), DOWN) == pytest.approx(5.0)
    # A plane behind the start gives a negative distance.
    assert jt.crossing_distance_m(normal, (0, 0, 2), (0, 0, 0), DOWN) == pytest.approx(-2.0)
    tilted = tuple(float(v) for v in plane_normal(0.0, 60.0))
    s = jt.crossing_distance_m(tilted, (0, 0, -5), (1.0, 0, 0), DOWN)
    where = np.array([1.0, 0.0, -s])
    assert np.dot(tilted, where - np.array([0, 0, -5.0])) == pytest.approx(0.0, abs=1e-12)


def test_apparent_length_of_a_perpendicular_and_of_an_inclined_hole() -> None:
    """Eq. G4: b / |N·t|."""
    flat = (0.0, 0.0, 1.0)
    assert jt.apparent_length_m(0.1, flat, DOWN) == pytest.approx(0.1)
    inclined = (sin(radians(60)), 0.0, -cos(radians(60)))  # 60 degrees off the normal
    assert jt.apparent_length_m(0.1, flat, inclined) == pytest.approx(0.2)
    crossing = jt.hole_crossings([disc()], *path((0, 0, 0), DOWN, 10.0))[0]
    assert (crossing.md_m, crossing.length_m) == pytest.approx((5.0, 0.1))
    assert (crossing.md_start_m, crossing.md_end_m) == pytest.approx((4.95, 5.05))
    crossing = jt.hole_crossings([disc(radius_m=20.0)], *path((0, 0, 0), inclined, 20.0))[0]
    assert crossing.md_m == pytest.approx(10.0)
    assert crossing.length_m == pytest.approx(0.2)
    assert crossing.cos_angle == pytest.approx(0.5)


def test_a_hole_outside_the_radius_does_not_cross() -> None:
    plane = disc(radius_m=1.0)
    assert len(jt.hole_crossings([plane], *path((0.99, 0, 0), DOWN, 10.0))) == 1
    assert jt.hole_crossings([plane], *path((1.01, 0, 0), DOWN, 10.0)) == []
    # A hole that stops short of the plane, or starts beyond it, does not cross either.
    assert jt.hole_crossings([plane], *path((0, 0, 0), DOWN, 4.0)) == []
    assert jt.hole_crossings([plane], *path((0, 0, -6.0), DOWN, 4.0)) == []


def test_a_hole_along_the_plane_does_not_cross() -> None:
    flat = (0.0, 0.0, 1.0)
    along = (1.0, 0.0, 0.0)
    assert jt.crossing_distance_m(flat, (0, 0, -5), (0, 0, 0), along) is None  # parallel
    assert jt.crossing_distance_m(flat, (0, 0, -5), (-3, 0, -5), along) is None  # inside it
    assert jt.hole_crossings([disc(radius_m=50.0)], *path((-3, 0, -5.0), along, 10.0)) == []
    assert jt.hole_crossings([disc(radius_m=50.0)], *path((-3, 0, -4.0), along, 10.0)) == []
    with pytest.raises(ValueError, match="runs along the plane"):
        jt.apparent_length_m(0.1, flat, along)


def test_the_interval_is_cut_at_the_ends_of_the_hole() -> None:
    crossing = jt.hole_crossings([disc(thickness_m=0.4)], *path((0, 0, 0), DOWN, 5.1))[0]
    assert (crossing.md_start_m, crossing.md_end_m) == pytest.approx((4.8, 5.1))


def test_a_bent_hole_is_followed_segment_by_segment() -> None:
    md = np.array([0.0, 3.0, 8.0])
    xyz = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, -3.0], [3.0, 0.0, -7.0]])  # 3-4-5 second leg
    crossing = jt.hole_crossings([disc(radius_m=5.0)], md, xyz)[0]
    assert crossing.md_m == pytest.approx(3.0 + 2.5)
    assert crossing.length_m == pytest.approx(0.1 / 0.8)


def test_what_a_plane_does() -> None:
    assert disc().effect == jt.OPEN
    assert disc(filling="clay", strength_factor=0.3).effect == jt.FILLED
    assert disc(thickness_m=0.0).effect == jt.TIGHT
    layer = jt.Plane("J002", "thin_layer", (0, 0, -5), (0, 0, 1), inf, 0.03, unit="hard")
    assert layer.effect == jt.THIN_LAYER
    table = jt.joints_table([disc(), layer])
    assert list(table["joint_id"]) == ["J001", "J002"]
    assert table["radius_m"].isna().tolist() == [False, True]
    assert table["unit_name"].isna().tolist() == [True, False]
    assert table["unit_name"].iloc[1] == "hard"


# ------------------------------------------------------------------------ engine


def joint_raw(feature: dict[str, Any], length_m: float = 1.0, **units_: Any) -> dict[str, Any]:
    """The base hole of the time-domain tests (collar at 20 m, vertical) with one
    analytic feature at 0.5 m."""
    raw = time_raw(KIT_TOP_HAMMER, length_m)
    raw["geology"]["units"] |= units_
    raw["geology"]["features"] = [{"strike_deg": 0, "dip_deg": 0, **feature}]
    return raw


CENTER = [10.5, 10.5, 19.5]


def test_a_filled_joint_weakens_the_rock_over_its_apparent_length() -> None:
    feature = {"type": "joint", "center_m": CENTER, "radius_m": 1.0, "aperture_m": 0.1,
               "filling": "clay", "strength_factor": 0.5}  # fmt: skip
    result = run(joint_raw(feature))
    truth = result.interval_truth
    inside = truth[truth["from_md_m"].between(0.45, 0.5)]
    outside = truth[truth["from_md_m"].between(0.25, 0.35)]
    assert inside["s_break_MPa"].to_numpy() == pytest.approx(0.5 * outside["s_break_MPa"].iloc[0])
    assert inside["e_threshold_J"].to_numpy() == pytest.approx(
        0.5 * outside["e_threshold_J"].iloc[0]
    )
    assert inside["rop_true_m_s"].min() > 1.5 * outside["rop_true_m_s"].max()
    assert (truth["void_frac"] == 0.0).all()
    events = result.truth["event_truth"]
    assert list(events["type"]) == ["joint_cross"]
    assert (events["md_start_m"].iloc[0], events["md_end_m"].iloc[0]) == pytest.approx((0.45, 0.55))
    assert events["cause"].iloc[0] == "J001"
    joints = result.truth["joints"]
    assert (joints["kind"].iloc[0], joints["filling"].iloc[0]) == ("joint", "clay")
    assert [f for f in check_log(result.log).findings if f.severity == "error"] == []


def test_a_tight_joint_is_recorded_and_changes_nothing() -> None:
    feature = {"type": "joint", "center_m": CENTER, "radius_m": 1.0}
    with_joint, without = run(joint_raw(feature)), run(time_raw(KIT_TOP_HAMMER, 1.0))
    columns = ["rop_true_m_s", "wob_true_N", "s_break_MPa"]
    assert with_joint.interval_truth[columns].equals(without.interval_truth[columns])
    events = with_joint.truth["event_truth"]
    assert list(events["type"]) == ["joint_cross"]
    assert events["md_start_m"].iloc[0] == events["md_end_m"].iloc[0] == pytest.approx(0.5)
    assert "joints" not in without.truth


def test_an_open_joint_is_an_opening() -> None:
    feature = {"type": "joint", "center_m": CENTER, "radius_m": 1.0, "aperture_m": 0.06}
    result = run(joint_raw(feature))
    events = result.truth["event_truth"].set_index("type")
    assert (events.loc["contact_loss", "md_start_m"], events.loc["contact_loss", "md_end_m"]) == (
        pytest.approx(0.47),
        pytest.approx(0.53),
    )
    assert events.loc["contact_loss", "cause"] == "joint"
    assert events.loc["contact_regain", "md_start_m"] >= 0.53
    both = result.interval.merge(result.interval_truth, on=KEY, validate="one_to_one")
    total = float(both["rock_length_m"].sum())
    assert total == pytest.approx(1.0 - 0.06, abs=2e-3)
    # The opening counts as void in the truth of its intervals: 3 cm of each 5 cm.
    near = both[both["from_md_m"].between(0.45, 0.5)]
    assert near["void_frac"].to_numpy() == pytest.approx([0.6, 0.6])


def test_a_thin_layer_brings_the_rock_of_its_unit() -> None:
    hard = {"class": "hard", "ucs_mean_mpa": 300, "ucs_cv": 0.0}
    feature = {"type": "thin_layer", "point_m": CENTER, "thickness_m": 0.05, "unit": "hard"}
    result = run(joint_raw(feature, hard=hard))
    truth = result.interval_truth
    layer = truth[np.isclose(truth["from_md_m"], 0.45) | np.isclose(truth["from_md_m"], 0.5)]
    rest = truth[truth["from_md_m"].between(0.2, 0.35)]
    # Half of each of the two intervals is the layer (0.475 to 0.525 m).
    assert layer["ucs_MPa"].to_numpy() == pytest.approx(0.5 * (100.0 + 300.0))
    assert rest["ucs_MPa"].to_numpy() == pytest.approx(100.0)
    assert layer["rop_true_m_s"].max() < 0.8 * rest["rop_true_m_s"].min()
    events = result.truth["event_truth"]
    assert events["md_end_m"].iloc[0] - events["md_start_m"].iloc[0] == pytest.approx(0.05)
    assert result.truth["joints"]["unit_name"].iloc[0] == "hard"


def test_analytic_features_are_checked() -> None:
    feature = {"type": "thin_layer", "point_m": CENTER, "thickness_m": 0.05, "unit": "nowhere"}
    with pytest.raises(ValidationError, match=r"features\[0\]\.unit 'nowhere'"):
        Scenario.model_validate(joint_raw(feature))
    raw = joint_raw({"type": "joint", "center_m": CENTER, "radius_m": 1.0})
    raw["engine"]["kind"] = "quasi_static"
    raw["equipment"][0].pop("logger")
    with pytest.raises(ValidationError, match=r"geology\.features\[0\] \(type joint\)"):
        Scenario.model_validate(raw)
