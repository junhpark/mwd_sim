from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from mwd_sim.config import Scenario
from mwd_sim.drilling.pattern import (
    Hole,
    check_holes_in_grid,
    direction_vector,
    generate_holes,
)


def holes_for(raw: dict[str, Any], **pattern_overrides: Any) -> tuple[Scenario, list[Hole]]:
    raw["pattern"].update(pattern_overrides)
    cfg = Scenario.model_validate(raw)
    return cfg, generate_holes(cfg.pattern, [rig.id for rig in cfg.rigs])


def collars(holes: list[Hole]) -> np.ndarray:
    return np.array([hole.collar_m for hole in holes])


def test_direction_vector_conventions() -> None:
    assert direction_vector(90, 0) == pytest.approx([0, 0, -1])
    assert direction_vector(0, 90) == pytest.approx([1, 0, 0])
    assert direction_vector(0, 0) == pytest.approx([0, 1, 0])
    assert direction_vector(45, 180) == pytest.approx([0, -np.sqrt(0.5), -np.sqrt(0.5)])
    for dip, azimuth in [(90, 0), (70, 35), (0, 90), (-10, 200)]:
        assert np.linalg.norm(direction_vector(dip, azimuth)) == pytest.approx(1.0)


def test_bench_grid_count_spacing_and_stagger(bench_raw: dict[str, Any]) -> None:
    cfg, holes = holes_for(bench_raw)
    assert len(holes) == 96
    assert len({hole.hole_id for hole in holes}) == 96
    xyz = collars(holes).reshape(8, 12, 3)
    assert np.allclose(np.diff(xyz[:, :, 0], axis=1), 6.0)
    assert np.allclose(np.diff(xyz[:, 0, 1]), 5.0)
    assert np.allclose(xyz[0::2, 0, 0], 7.0)
    assert np.allclose(xyz[1::2, 0, 0], 10.0)
    assert np.allclose(xyz[:, :, 2], 16.0)
    for hole in holes:
        assert np.linalg.norm(hole.direction) == pytest.approx(1.0)
        assert hole.toe_m == pytest.approx((hole.collar_m[0], hole.collar_m[1], 1.0))
    check_holes_in_grid(holes, cfg.geology.grid)


def test_bench_grid_without_stagger(bench_raw: dict[str, Any]) -> None:
    _, holes = holes_for(bench_raw, staggered=False)
    assert np.allclose(collars(holes).reshape(8, 12, 3)[:, 0, 0], 7.0)


def test_face_parallel_count_spacing_and_direction(drift_raw: dict[str, Any]) -> None:
    cfg, holes = holes_for(drift_raw)
    assert len(holes) == 42
    xyz = collars(holes).reshape(6, 7, 3)
    assert np.allclose(xyz[:, :, 0], 2.0)
    assert np.allclose(np.diff(xyz[:, :, 1], axis=1), 5.0 / 6)
    assert np.allclose(np.diff(xyz[:, :, 2], axis=0), 4.5 / 5)
    assert xyz[0, 0] == pytest.approx([2.0, 1.5, 1.0])
    assert xyz[-1, -1] == pytest.approx([2.0, 6.5, 5.5])
    for hole in holes:
        assert hole.direction == pytest.approx((1.0, 0.0, 0.0))
        assert hole.toe_m[0] == pytest.approx(6.0)
    check_holes_in_grid(holes, cfg.geology.grid)


def test_points_along_hole(drift_raw: dict[str, Any]) -> None:
    _, holes = holes_for(drift_raw)
    points = holes[0].points(np.array([0.0, 1.5, 4.0]))
    assert points == pytest.approx(np.array([[2.0, 1.5, 1.0], [3.5, 1.5, 1.0], [6.0, 1.5, 1.0]]))


def test_round_robin_assignment(bench_raw: dict[str, Any]) -> None:
    _, holes = holes_for(bench_raw, assignment="round_robin")
    assert [hole.rig_id for hole in holes[:4]] == ["R1", "R2", "R1", "R2"]
    assert sum(hole.rig_id == "R1" for hole in holes) == 48


def test_by_row_assignment(bench_raw: dict[str, Any]) -> None:
    _, holes = holes_for(bench_raw, assignment="by_row")
    for hole in holes:
        assert hole.rig_id == ("R1" if hole.row % 2 == 0 else "R2")


def test_by_block_assignment(bench_raw: dict[str, Any]) -> None:
    _, holes = holes_for(bench_raw, assignment="by_block")
    for hole in holes:
        assert hole.rig_id == ("R1" if hole.col < 6 else "R2")


def test_drilling_order_counts_up_per_rig(bench_raw: dict[str, Any]) -> None:
    _, holes = holes_for(bench_raw)
    for rig_id in ("R1", "R2"):
        orders = [hole.order for hole in holes if hole.rig_id == rig_id]
        assert orders == list(range(48))


def test_hole_outside_grid_is_an_error(bench_raw: dict[str, Any]) -> None:
    cfg, holes = holes_for(bench_raw, hole_length_m=17.0)
    with pytest.raises(ValueError, match="toe of hole H001"):
        check_holes_in_grid(holes, cfg.geology.grid)
    cfg, holes = holes_for(bench_raw, hole_length_m=15.0, cols=13)
    with pytest.raises(ValueError, match="collar of hole"):
        check_holes_in_grid(holes, cfg.geology.grid)
