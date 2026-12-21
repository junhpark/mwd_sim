"""Build a RockGrid from the geology section of a scenario (docs/v0/PHYSICS.md §2)."""

from __future__ import annotations

import numpy as np

from mwd_sim.config import FractureZoneConfig, GeologyConfig, VoidConfig
from mwd_sim.geology.features import fracture_zone_mask, void_mask
from mwd_sim.geology.fields import boundary_surface, gaussian_field
from mwd_sim.geology.grid import RockGrid
from mwd_sim.units import mpa_to_pa


def _cell_centers(cfg: GeologyConfig) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    grid = cfg.grid
    x, y, z = (
        o + (np.arange(n) + 0.5) * c
        for o, n, c in zip(grid.origin_m, grid.shape, grid.cell_m, strict=True)
    )
    return x, y, z


def layer_boundaries(cfg: GeologyConfig, rng: np.random.Generator) -> np.ndarray:
    """Bottom surfaces of all layers but the last, shape (n_layers - 1, nx, ny) (eq. G1).

    Each boundary gets its own undulation. A boundary is clipped so that it never
    rises above the one before it, which keeps the layer order intact.
    """
    grid, layering = cfg.grid, cfg.layering
    nx, ny, _ = grid.shape
    x, y, _ = _cell_centers(cfg)
    xx, yy = np.meshgrid(x, y, indexing="ij")
    corr_cells = (
        layering.undulation_corr_len_m / grid.cell_m[0],
        layering.undulation_corr_len_m / grid.cell_m[1],
    )
    surfaces = np.empty((len(layering.sequence) - 1, nx, ny))
    cumulative_m = 0.0
    for i, layer in enumerate(layering.sequence[:-1]):
        cumulative_m += layer.thickness_m or 0.0
        undulation = layering.undulation_m * gaussian_field((nx, ny), corr_cells, rng)
        surface = boundary_surface(
            xx,
            yy,
            z_ref_m=grid.top_z_m - cumulative_m,
            dip_deg=layering.dip_deg,
            dip_dir_deg=layering.dip_dir_deg,
            ref_point_m=layering.ref_point_m,
            undulation_m=undulation,
        )
        surfaces[i] = surface if i == 0 else np.minimum(surface, surfaces[i - 1])
    return surfaces


def lognormal_ucs_pa(ucs_mean_mpa: np.ndarray, ucs_cv: np.ndarray, g: np.ndarray) -> np.ndarray:
    """Spatially correlated lognormal strength (eq. G2), returned in Pa."""
    sigma2 = np.log1p(np.square(ucs_cv))
    ln_ucs = np.log(ucs_mean_mpa) - sigma2 / 2.0 + np.sqrt(sigma2) * g
    return mpa_to_pa(np.exp(ln_ucs))


def build_grid(cfg: GeologyConfig, rng: np.random.Generator) -> RockGrid:
    """Generate the rock grid: layers (eq. G1), strength field (eq. G2), structures (§2.4)."""
    grid = cfg.grid
    x, y, z = _cell_centers(cfg)
    names = cfg.unit_names
    units = [cfg.units[name] for name in names]

    # Layer index of a cell = number of boundaries above its centre.
    surfaces = layer_boundaries(cfg, rng)
    layer_index = (z[None, None, None, :] < surfaces[:, :, :, None]).sum(axis=0)
    layer_unit = np.array([names.index(layer.unit) for layer in cfg.layering.sequence])
    unit_id = layer_unit[layer_index].astype(np.int16)

    corr_cells = tuple(c / d for c, d in zip(cfg.ucs_field.corr_len_m, grid.cell_m, strict=True))
    g = gaussian_field(grid.shape, corr_cells, rng)
    ucs_pa = lognormal_ucs_pa(
        np.array([u.ucs_mean_mpa for u in units])[unit_id],
        np.array([u.ucs_cv for u in units])[unit_id],
        g,
    )
    abrasivity = np.array([u.abrasivity for u in units])[unit_id]
    fracture_index = np.array([u.fracture_index for u in units])[unit_id]
    is_void = np.zeros(grid.shape, dtype=bool)

    xx, yy, zz = x[:, None, None], y[None, :, None], z[None, None, :]
    for feature in cfg.features:
        if isinstance(feature, FractureZoneConfig):
            mask = fracture_zone_mask(xx, yy, zz, feature)
            ucs_pa = np.where(mask, ucs_pa * feature.ucs_factor, ucs_pa)
            fracture_index = np.where(
                mask, np.maximum(fracture_index, feature.fracture_index), fracture_index
            )
        elif isinstance(feature, VoidConfig):
            is_void = is_void | void_mask(xx, yy, zz, feature)
        # Joints and thin layers are placed analytically (geology/joints.py).

    return RockGrid(
        origin_m=grid.origin_m,
        cell_m=grid.cell_m,
        unit_names=names,
        unit_id=unit_id,
        ucs_pa=ucs_pa,
        abrasivity=abrasivity,
        fracture_index=fracture_index,
        is_void=is_void,
    )
