"""Effects applied on top of the ideal response (docs/v0/PHYSICS.md §5).

Order of application: rock samples -> commands (with collaring) -> drilling model ->
fracture and void -> wear -> limits -> rod change -> sensor model.
"""

from __future__ import annotations

import numpy as np

from mwd_sim.config import BitWearConfig


def fracture_pr_factor(fracture_index: np.ndarray, pr_gain: float) -> np.ndarray:
    """Penetration rate multiplier in fractured rock (§5.1): ``1 + a_f * fracture_index``."""
    return 1.0 + pr_gain * np.asarray(fracture_index, dtype=float)


def abrasive_metres(
    abrasivity: np.ndarray, dz_m: float, start_m: float, skip: np.ndarray | None = None
) -> np.ndarray:
    """Abrasive metres on the bit at the start of each sample (eq. E1, ``m_abr``).

    ``skip`` marks samples that do not wear the bit (voids). The returned array has
    one extra element: the value after the last sample.
    """
    step = np.asarray(abrasivity, dtype=float) * dz_m
    if skip is not None:
        step = np.where(skip, 0.0, step)
    return start_m + np.concatenate([[0.0], np.cumsum(step)])


def wear_factor(abrasive_m: np.ndarray, w_max: float, wear_length_m: float) -> np.ndarray:
    """Penetration rate multiplier of a worn bit (eq. E1)."""
    return 1.0 - w_max * (1.0 - np.exp(-np.asarray(abrasive_m, dtype=float) / wear_length_m))


def draw_bit_life_m(wear: BitWearConfig, rng: np.random.Generator) -> float:
    """Life of a new bit: ``bit_life_m`` within +/- ``bit_life_spread`` (§5.2)."""
    return wear.bit_life_m * (1.0 + wear.bit_life_spread * rng.uniform(-1.0, 1.0))


def rod_change_mask(joints: np.ndarray, n_samples: int) -> tuple[np.ndarray, np.ndarray]:
    """Samples affected by rod changes (§5.5).

    Returns ``(mask, starts)``: ``starts`` marks the first sample after a connection,
    ``mask`` that sample and the following ``n_samples - 1`` (none with 0).
    """
    starts = np.concatenate([[False], np.diff(joints) > 0])
    if n_samples <= 0:
        return np.zeros(len(starts), dtype=bool), starts
    mask = np.convolve(starts, np.ones(n_samples), mode="full")[: len(starts)] > 0
    return mask, starts
