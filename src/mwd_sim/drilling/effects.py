"""Effects applied on top of the ideal rig response (docs/v0/PHYSICS.md §5).

Order of application: rock samples -> controls (with collaring) -> drilling model ->
fracture and void -> wear -> rig limits -> rod change -> sensor noise.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from mwd_sim.config import BitWearConfig, SensorNoiseConfig
from mwd_sim.rigs.base import RigState

EVENT_NONE = ""
EVENT_COLLAR = "collar"
EVENT_ROD_CHANGE = "rod_change"
EVENT_DROPOUT = "dropout"
EVENT_SPIKE = "spike"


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


def replace_bit_if_worn(state: RigState, wear: BitWearConfig, rng: np.random.Generator) -> bool:
    """Fit a new bit for the next hole once the drilled length exceeds the bit life (§5.2)."""
    if not wear.enabled or state.bit_drilled_m <= state.bit_life_m:
        return False
    state.bit_id += 1
    state.bit_drilled_m = 0.0
    state.bit_abrasive_m = 0.0
    state.bit_life_m = draw_bit_life_m(wear, rng)
    return True


def rod_change_mask(
    depth_m: np.ndarray, rod_length_m: float, n_samples: int
) -> tuple[np.ndarray, np.ndarray]:
    """Samples affected by rod changes (§5.5).

    Returns ``(mask, starts)``: ``starts`` marks the first sample after the depth
    passes a multiple of the rod length, ``mask`` that sample and the following
    ``n_samples - 1``.
    """
    joints = np.floor(np.asarray(depth_m, dtype=float) / rod_length_m)
    starts = np.concatenate([[False], np.diff(joints) > 0])
    mask = np.convolve(starts, np.ones(n_samples), mode="full")[: len(starts)] > 0
    return mask, starts


@dataclass(frozen=True)
class SensorOutput:
    values: dict[str, np.ndarray]
    dropout: np.ndarray  # per record: any channel dropped out
    spike: np.ndarray  # per record: any channel spiked


def apply_sensor(
    values: dict[str, np.ndarray],
    gain: dict[str, float],
    noise_scale: dict[str, np.ndarray],
    cfg: SensorNoiseConfig,
    rng: np.random.Generator,
) -> SensorOutput:
    """Sensor model for logged records (§5.6).

    Each channel gets its gain, multiplicative lognormal noise with standard
    deviation ``noise_cv * noise_scale``, dropouts (value 0) and spikes (value times
    a factor between ``spike_min`` and ``spike_max``), drawn independently per value.
    """
    n = len(next(iter(values.values())))
    out: dict[str, np.ndarray] = {}
    dropout_any = np.zeros(n, dtype=bool)
    spike_any = np.zeros(n, dtype=bool)
    for name, true_value in values.items():
        scale = noise_scale.get(name, 1.0)
        noisy = (
            true_value * gain.get(name, 1.0) * np.exp(cfg.noise_cv * scale * rng.standard_normal(n))
        )
        spike = rng.random(n) < cfg.p_spike
        factor = rng.uniform(cfg.spike_min, cfg.spike_max, n)
        dropout = rng.random(n) < cfg.p_dropout
        noisy = np.where(spike, noisy * factor, noisy)
        noisy = np.where(dropout, 0.0, noisy)
        out[name] = noisy
        spike_any |= spike & ~dropout
        dropout_any |= dropout
    return SensorOutput(values=out, dropout=dropout_any, spike=spike_any)
