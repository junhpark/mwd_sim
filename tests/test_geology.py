from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from mwd_sim.config import GeologyConfig, Scenario
from mwd_sim.geology import build_grid
from mwd_sim.geology.build import layer_boundaries
from mwd_sim.geology.features import plane_normal
from mwd_sim.geology.fields import boundary_surface, gaussian_field


def simple_geology(**overrides: Any) -> GeologyConfig:
    """Two flat layers in a 40 x 40 x 20 m block, no structures."""
    data: dict[str, Any] = {
        "grid": {"origin_m": [0, 0, 0], "size_m": [40, 40, 20], "cell_m": [1, 1, 0.5]},
        "units": {
            "soft": {"class": "soft", "ucs_mean_mpa": 40, "ucs_cv": 0.25},
            "hard": {"class": "hard", "ucs_mean_mpa": 160, "ucs_cv": 0.15},
        },
        "layering": {
            "ref_point_m": [20, 20],
            "sequence": [{"unit": "soft", "thickness_m": 8}, {"unit": "hard"}],
        },
        "ucs_field": {"corr_len_m": [4, 4, 1]},
    }
    data.update(overrides)
    return GeologyConfig.model_validate(data)


def lag1_correlation(field: np.ndarray) -> float:
    return float(np.corrcoef(field[:-1].ravel(), field[1:].ravel())[0, 1])


# ----------------------------------------------------------------------------- fields


@pytest.mark.parametrize("shape", [(200, 150), (60, 50, 40)])
def test_gaussian_field_has_zero_mean_and_unit_variance(shape: tuple[int, ...]) -> None:
    field = gaussian_field(shape, [6.0] * len(shape), np.random.default_rng(0))
    assert field.shape == shape
    assert field.mean() == pytest.approx(0.0, abs=1e-12)
    assert field.var() == pytest.approx(1.0, rel=1e-9)
    # Uniform variance: an edge slab is no more variable than the interior.
    edge, interior = field[:5].var(), field[20:40].var()
    assert 0.5 < edge / interior < 2.0


def test_longer_correlation_length_raises_neighbour_correlation() -> None:
    short = gaussian_field((300, 300), (2.0, 2.0), np.random.default_rng(1))
    long = gaussian_field((300, 300), (12.0, 12.0), np.random.default_rng(1))
    assert lag1_correlation(short) < lag1_correlation(long)
    # Correlation model exp(-(r / L)^2) at lag 1.
    assert lag1_correlation(short) == pytest.approx(np.exp(-1 / 4), abs=0.05)
    assert lag1_correlation(long) == pytest.approx(np.exp(-1 / 144), abs=0.02)


def test_gaussian_field_is_reproducible() -> None:
    a = gaussian_field((30, 20, 10), (3, 3, 2), np.random.default_rng(5))
    b = gaussian_field((30, 20, 10), (3, 3, 2), np.random.default_rng(5))
    c = gaussian_field((30, 20, 10), (3, 3, 2), np.random.default_rng(6))
    assert np.array_equal(a, b)
    assert not np.array_equal(a, c)


def test_boundary_is_flat_without_dip() -> None:
    xx, yy = np.meshgrid(np.arange(10.0), np.arange(8.0), indexing="ij")
    z = boundary_surface(xx, yy, 12.0, 0.0, 90.0, (5.0, 4.0))
    assert np.allclose(z, 12.0)


@pytest.mark.parametrize(
    ("dip_dir_deg", "step"), [(90.0, (1, 0)), (0.0, (0, 1)), (270.0, (-1, 0)), (180.0, (0, -1))]
)
def test_boundary_gets_lower_in_dip_direction(dip_dir_deg: float, step: tuple[int, int]) -> None:
    ref = (5.0, 4.0)
    z_ref = boundary_surface(np.array(ref[0]), np.array(ref[1]), 12.0, 20.0, dip_dir_deg, ref)
    z_down = boundary_surface(
        np.array(ref[0] + step[0]), np.array(ref[1] + step[1]), 12.0, 20.0, dip_dir_deg, ref
    )
    assert z_ref == pytest.approx(12.0)
    assert z_down == pytest.approx(12.0 - np.tan(np.deg2rad(20.0)))


# ------------------------------------------------------------------------------ build


def test_same_seed_gives_same_grid(bench_raw: dict[str, Any]) -> None:
    cfg = Scenario.model_validate(bench_raw).geology
    a = build_grid(cfg, np.random.default_rng(3))
    b = build_grid(cfg, np.random.default_rng(3))
    c = build_grid(cfg, np.random.default_rng(4))
    for key in ("unit_id", "ucs_pa", "abrasivity", "fracture_index", "is_void"):
        assert np.array_equal(getattr(a, key), getattr(b, key))
    assert not np.array_equal(a.ucs_pa, c.ucs_pa)


def test_unit_mean_strength_matches_config() -> None:
    cfg = simple_geology(
        grid={"origin_m": [0, 0, 0], "size_m": [120, 120, 20], "cell_m": [1, 1, 0.5]},
        layering={
            "ref_point_m": [60, 60],
            "sequence": [{"unit": "soft", "thickness_m": 8}, {"unit": "hard"}],
        },
    )
    grid = build_grid(cfg, np.random.default_rng(0))
    for i, name in enumerate(grid.unit_names):
        ucs_mpa = grid.ucs_pa[grid.unit_id == i] / 1e6
        unit = cfg.units[name]
        assert ucs_mpa.mean() == pytest.approx(unit.ucs_mean_mpa, rel=0.10)
        assert ucs_mpa.std() / ucs_mpa.mean() == pytest.approx(unit.ucs_cv, rel=0.25)
        assert ucs_mpa.min() > 0


def test_flat_layers_follow_thickness() -> None:
    grid = build_grid(simple_geology(), np.random.default_rng(0))
    z = grid.centers("z")
    assert grid.unit_names == ("soft", "hard")
    assert np.all(grid.unit_id[:, :, z > 12.0] == 0)
    assert np.all(grid.unit_id[:, :, z < 12.0] == 1)
    assert np.all(grid.abrasivity[grid.unit_id == 0] == 0.4)


def test_dipping_layers_deepen_down_dip() -> None:
    cfg = simple_geology(
        layering={
            "ref_point_m": [20, 20],
            "dip_deg": 10,
            "dip_dir_deg": 90,
            "sequence": [{"unit": "soft", "thickness_m": 8}, {"unit": "hard"}],
        }
    )
    grid = build_grid(cfg, np.random.default_rng(0))
    soft_thickness = (grid.unit_id == 0).sum(axis=2) * grid.cell_m[2]
    # Dip towards +x: the soft layer thickens eastwards and is uniform along y.
    assert np.all(np.diff(soft_thickness[:, 0]) >= 0)
    assert soft_thickness[-1, 0] > soft_thickness[0, 0] + 5.0
    assert np.all(soft_thickness == soft_thickness[:, :1])
    centre = soft_thickness[19:21, 20].mean()
    assert centre == pytest.approx(8.0, abs=0.5)


def test_undulating_boundaries_keep_layer_order(drift_raw: dict[str, Any]) -> None:
    drift_raw["geology"]["layering"]["undulation_m"] = 2.0
    cfg = Scenario.model_validate(drift_raw).geology
    surfaces = layer_boundaries(cfg, np.random.default_rng(0))
    assert surfaces.shape == (2, 120, 80)
    assert np.all(surfaces[1] <= surfaces[0])


def test_fracture_zone_only_changes_cells_near_plane() -> None:
    zone = {
        "type": "fracture_zone",
        "point_m": [20.5, 20, 10],
        "strike_deg": 0,
        "dip_deg": 90,
        "thickness_m": 2.5,
        "ucs_factor": 0.4,
        "fracture_index": 0.8,
    }
    base = build_grid(simple_geology(), np.random.default_rng(0))
    grid = build_grid(simple_geology(features=[zone]), np.random.default_rng(0))
    # Vertical plane striking north through x = 20.5: cells with |x - 20.5| <= 1.25.
    inside = np.abs(grid.centers("x") - 20.5) <= 1.25
    assert inside.sum() == 3
    assert np.all(grid.fracture_index[inside] == 0.8)
    assert np.allclose(grid.ucs_pa[inside], 0.4 * base.ucs_pa[inside])
    assert np.array_equal(grid.ucs_pa[~inside], base.ucs_pa[~inside])
    assert np.array_equal(grid.fracture_index[~inside], base.fracture_index[~inside])
    assert not grid.is_void.any()


def test_plane_normal_follows_right_hand_rule() -> None:
    assert np.allclose(plane_normal(0.0, 0.0), [0, 0, 1])
    # Strike north, dip 90: the plane dips east, normal points east.
    assert np.allclose(plane_normal(0.0, 90.0), [1, 0, 0], atol=1e-12)
    assert np.allclose(plane_normal(90.0, 90.0), [0, -1, 0], atol=1e-12)


def test_void_only_marks_cells_inside_ellipsoid() -> None:
    void = {"type": "void", "center_m": [10, 30, 6], "radii_m": [3, 2, 1.5]}
    base = build_grid(simple_geology(), np.random.default_rng(0))
    grid = build_grid(simple_geology(features=[void]), np.random.default_rng(0))
    x, y, z = np.meshgrid(grid.centers("x"), grid.centers("y"), grid.centers("z"), indexing="ij")
    inside = ((x - 10) / 3) ** 2 + ((y - 30) / 2) ** 2 + ((z - 6) / 1.5) ** 2 <= 1
    assert inside.sum() > 50
    assert np.array_equal(grid.is_void, inside)
    assert np.array_equal(grid.ucs_pa, base.ucs_pa)


# ------------------------------------------------------------------------------- grid


def test_sample_reads_containing_cell() -> None:
    grid = build_grid(simple_geology(), np.random.default_rng(0))
    points = np.array([[0.2, 0.7, 0.1], [12.5, 30.99, 19.9], [40.0, 40.0, 20.0]])
    samples = grid.sample(points)
    assert samples.ucs_pa[0] == grid.ucs_pa[0, 0, 0]
    assert samples.ucs_pa[1] == grid.ucs_pa[12, 30, 39]
    assert samples.ucs_pa[2] == grid.ucs_pa[39, 39, 39]
    assert samples.unit_id.tolist() == [1, 0, 0]
    assert samples.depth_m[0] == 0.0
    assert len(samples) == 3


def test_sample_outside_grid_is_an_error() -> None:
    grid = build_grid(simple_geology(), np.random.default_rng(0))
    with pytest.raises(ValueError, match="outside the rock grid"):
        grid.sample(np.array([[5.0, 5.0, 5.0], [5.0, 5.0, 20.5]]))


def test_section_returns_slice_and_coordinates() -> None:
    grid = build_grid(simple_geology(), np.random.default_rng(0))
    section = grid.section("y", 10.2)
    assert set(section) == {
        "x_m", "z_m", "unit_id", "ucs_pa", "abrasivity", "fracture_index", "is_void",
    }  # fmt: skip
    assert section["ucs_pa"].shape == (40, 40)
    assert np.array_equal(section["ucs_pa"], grid.ucs_pa[:, 10, :])
    assert np.array_equal(section["x_m"], grid.centers("x"))
    assert grid.section("z", 0.0)["unit_id"].shape == (40, 40)
    with pytest.raises(ValueError, match="outside"):
        grid.section("x", 41.0)
    with pytest.raises(ValueError, match="axis"):
        grid.section("w", 1.0)
