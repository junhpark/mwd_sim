"""Sensor model for logged depth intervals (docs/v0/PHYSICS.md §5.6).

Gain, multiplicative noise, dropouts and spikes act on the interval values. Delay,
quantization, saturation and injected faults belong to the time-domain engine
(Phase 3).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from mwd_sim.config import SensorNoiseConfig


@dataclass(frozen=True)
class SensorOutput:
    values: dict[str, np.ndarray]  # NaN where the value dropped out
    dropout: dict[str, np.ndarray]  # per channel: value lost
    spike: dict[str, np.ndarray]  # per channel: value multiplied by a spike factor

    @property
    def dropout_any(self) -> np.ndarray:
        return np.logical_or.reduce(list(self.dropout.values()))

    @property
    def spike_any(self) -> np.ndarray:
        return np.logical_or.reduce(list(self.spike.values()))


def apply_sensor(
    values: dict[str, np.ndarray],
    gain: dict[str, float],
    noise_scale: dict[str, np.ndarray],
    cfg: SensorNoiseConfig,
    rng: np.random.Generator,
) -> SensorOutput:
    """Sensor model for logged records.

    Each channel gets its gain, multiplicative lognormal noise with standard
    deviation ``noise_cv * noise_scale``, dropouts (the value is lost: NaN) and spikes
    (the value times a factor between ``spike_min`` and ``spike_max``), drawn
    independently per value. A spiked value is kept as it is (docs/DATA_CONTRACT.md §5).
    The draws per channel keep the order of Phase 1: noise, spike, spike factor, dropout.
    """
    n = len(next(iter(values.values())))
    out: dict[str, np.ndarray] = {}
    dropouts: dict[str, np.ndarray] = {}
    spikes: dict[str, np.ndarray] = {}
    for name, true_value in values.items():
        scale = noise_scale.get(name, 1.0)
        noisy = (
            true_value * gain.get(name, 1.0) * np.exp(cfg.noise_cv * scale * rng.standard_normal(n))
        )
        spike = rng.random(n) < cfg.p_spike
        factor = rng.uniform(cfg.spike_min, cfg.spike_max, n)
        dropout = rng.random(n) < cfg.p_dropout
        noisy = np.where(spike, noisy * factor, noisy)
        out[name] = np.where(dropout, np.nan, noisy)
        spikes[name] = spike & ~dropout
        dropouts[name] = dropout
    return SensorOutput(values=out, dropout=dropouts, spike=spikes)
