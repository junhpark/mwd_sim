"""Smooth Gaussian random fields and layer boundary surfaces (docs/v0/PHYSICS.md §2.2, §2.3)."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from scipy.ndimage import gaussian_filter

_TRUNCATE = 4.0


def gaussian_field(
    shape: Sequence[int], corr_len_cells: Sequence[float], rng: np.random.Generator
) -> np.ndarray:
    """Zero-mean, unit-variance Gaussian random field in 2D or 3D.

    White noise is smoothed with a Gaussian filter and rescaled to unit standard
    deviation (eq. G1 undulation term and eq. G2 field ``g``). The filter standard
    deviation is half the correlation length, which gives the correlation function
    ``exp(-(r / corr_len)^2)``. The noise is generated on a padded periodic grid and
    cropped, so the variance is uniform up to the edges of the domain.
    """
    shape = tuple(int(n) for n in shape)
    if len(shape) != len(corr_len_cells):
        raise ValueError("shape and corr_len_cells must have the same number of axes")
    sigma = np.asarray(corr_len_cells, dtype=float) / 2.0
    if np.any(sigma < 0):
        raise ValueError("correlation lengths must not be negative")
    pad = np.ceil(_TRUNCATE * sigma).astype(int)
    padded_shape = tuple(int(n + p) for n, p in zip(shape, pad, strict=True))
    white = rng.standard_normal(padded_shape)
    smooth = gaussian_filter(white, sigma=sigma, mode="wrap", truncate=_TRUNCATE)
    field = smooth[tuple(slice(0, n) for n in shape)]
    field = field - field.mean()
    std = field.std()
    if std == 0.0:
        return np.zeros(shape)
    return field / std


def boundary_surface(
    x_m: np.ndarray,
    y_m: np.ndarray,
    z_ref_m: float,
    dip_deg: float,
    dip_dir_deg: float,
    ref_point_m: tuple[float, float],
    undulation_m: np.ndarray | float = 0.0,
) -> np.ndarray:
    """Elevation of a dipping layer boundary with undulation (eq. G1).

    ``dip_dir_deg`` is measured clockwise from north (+y); the surface gets lower
    in that direction. ``undulation_m`` is the term ``u(x, y)`` already in metres.
    """
    dip = np.deg2rad(dip_deg)
    dip_dir = np.deg2rad(dip_dir_deg)
    x0, y0 = ref_point_m
    along = (x_m - x0) * np.sin(dip_dir) + (y_m - y0) * np.cos(dip_dir)
    return z_ref_m - np.tan(dip) * along + undulation_m
