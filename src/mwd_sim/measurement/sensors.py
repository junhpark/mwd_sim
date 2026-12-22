"""Sensor models.

- Quasi-static engine (docs/v0/PHYSICS.md §5.6): gain, multiplicative noise, dropouts
  and spikes act on the values of a depth interval (:func:`apply_sensor`).
- Time-domain engine (docs/PHYSICS.md §11.4, eq. L2): every channel has a chain

      true value -> gain and offset -> first-order lag and pure delay
                 -> mean over the sample period -> noise -> saturation -> quantization

  :class:`SensorChain` runs the first half once per internal step; the controller
  reads its output. :class:`SampleStage` finishes a sample of the logger. Random
  numbers are drawn per sample (:class:`SampleNoise`), so their number and order do
  not depend on the internal step.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import exp, isnan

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


# ------------------------------------------------------------- time-domain engine

FAULT_NONE, FAULT_DROPOUT, FAULT_SPIKE = 0, 1, 2
FAULT_NAMES = {FAULT_DROPOUT: "dropout", FAULT_SPIKE: "spike"}


class SensorChain:
    """Gain, offset, first-order lag and pure delay of the channels of one
    configuration (first half of eq. L2), on plain lists.

    :meth:`step` takes the true values of one internal step. ``out`` then holds what
    the sensors show at this moment (the controller reads it) and the sums for the
    sample mean grow. :meth:`close` returns the means of the sample period.
    """

    __slots__ = (
        "n",
        "gain",
        "offset",
        "factor",
        "lagged",
        "rings",
        "position",
        "out",
        "_sum",
        "frozen",
        "frozen_value",
    )

    def __init__(
        self,
        gain: Sequence[float],
        offset: Sequence[float],
        tau_s: Sequence[float],
        delay_s: Sequence[float],
        dt_s: float,
    ) -> None:
        self.n = len(gain)
        self.gain = list(gain)
        self.offset = list(offset)
        self.factor = [1.0 if tau <= 0.0 else 1.0 - exp(-dt_s / tau) for tau in tau_s]
        self.lagged = [0.0] * self.n
        # A delay of k steps is a ring of k values: read the oldest, then overwrite it.
        self.rings: list[list[float] | None] = [
            [0.0] * round(delay / dt_s) if round(delay / dt_s) > 0 else None for delay in delay_s
        ]
        self.position = [0] * self.n
        self.out = [0.0] * self.n
        self._sum = [0.0] * self.n
        # An injected fault: this channel shows ``frozen_value`` whatever the true value.
        self.frozen = -1
        self.frozen_value = 0.0

    def prime(self, true: Sequence[float]) -> None:
        """Start as if the true values had been constant for a long time."""
        for i in range(self.n):
            value = self.gain[i] * true[i] + self.offset[i]
            self.lagged[i] = value
            self.out[i] = value
            ring = self.rings[i]
            if ring is not None:
                for k in range(len(ring)):
                    ring[k] = value
            self._sum[i] = 0.0

    def step(self, true: list[float]) -> None:
        """Take the true values of one internal step."""
        gain, offset, factor, lagged = self.gain, self.offset, self.factor, self.lagged
        rings, position, out, total = self.rings, self.position, self.out, self._sum
        for i in range(self.n):
            value = lagged[i] + factor[i] * (gain[i] * true[i] + offset[i] - lagged[i])
            lagged[i] = value
            ring = rings[i]
            if ring is not None:
                k = position[i]
                delayed = ring[k]
                ring[k] = value
                position[i] = k + 1 if k + 1 < len(ring) else 0
                value = delayed
            out[i] = value
            total[i] += value
        i = self.frozen
        if i >= 0:
            total[i] += self.frozen_value - out[i]
            out[i] = self.frozen_value

    def close(self, n_steps: int, means: list[float]) -> None:
        """Write the means over the last ``n_steps`` steps and start a new sample."""
        total = self._sum
        for i in range(self.n):
            means[i] = total[i] / n_steps
            total[i] = 0.0


class SampleNoise:
    """Random numbers of the samples of one hole: per sample and channel a standard
    normal value, a spike draw, a spike factor and a dropout draw.

    The numbers are drawn in blocks of whole samples, so the stream does not depend on
    how the time loop is stepped. Without noise nothing is drawn.
    """

    BLOCK = 256

    def __init__(self, rng: np.random.Generator, n_channels: int, cfg: SensorNoiseConfig) -> None:
        self.rng, self.n, self.cfg = rng, n_channels, cfg
        self._rows: list[tuple[list[float], list[float], list[float], list[float]]] = []
        self._next = 0

    def row(self) -> tuple[list[float], list[float], list[float], list[float]]:
        """Normal values, spike draws, spike factors and dropout draws of one sample."""
        if self._next >= len(self._rows):
            shape = (self.BLOCK, self.n)
            rng, cfg = self.rng, self.cfg
            normal = rng.standard_normal(shape).tolist()
            spike = rng.random(shape).tolist()
            factor = rng.uniform(cfg.spike_min, cfg.spike_max, shape).tolist()
            dropout = rng.random(shape).tolist()
            self._rows = list(zip(normal, spike, factor, dropout, strict=True))
            self._next = 0
        row = self._rows[self._next]
        self._next += 1
        return row


class SampleStage:
    """Second half of eq. L2 for one sample: noise, dropouts and spikes, saturation
    and quantization of the means of a sample period.

    ``values`` holds the result (NaN for a value that dropped out), ``fault`` the kind
    of random fault per channel, ``factor`` the multiplier that the noise and a spike
    put on the value, ``saturated`` whether the value was cut at an end of the range.
    """

    def __init__(
        self,
        low: Sequence[float],
        high: Sequence[float],
        resolution: Sequence[float],
        noise_cv: Sequence[float],
        cfg: SensorNoiseConfig,
        noise: SampleNoise | None,
    ) -> None:
        self.n = len(low)
        self.low, self.high, self.resolution = list(low), list(high), list(resolution)
        self.noise_cv = list(noise_cv)
        self.p_spike, self.p_dropout = cfg.p_spike, cfg.p_dropout
        self.noise = noise
        self.values = [0.0] * self.n
        self.fault = [FAULT_NONE] * self.n
        self.factor = [1.0] * self.n
        self.saturated = [False] * self.n
        self.hold = -1  # a frozen channel: its value stays what the last sample showed

    def apply(self, means: Sequence[float], scale: Sequence[float] | None = None) -> bool:
        """Finish one sample. ``scale`` multiplies the noise spread per channel.
        Returns True if a channel was saturated."""
        values, fault, factors, saturated = self.values, self.fault, self.factor, self.saturated
        low, high, resolution = self.low, self.high, self.resolution
        row = self.noise.row() if self.noise is not None else None
        any_saturated = False
        hold = self.hold
        for i in range(self.n):
            if i == hold:
                fault[i] = FAULT_NONE
                factors[i] = 1.0
                any_saturated = any_saturated or saturated[i]
                continue
            value = means[i]
            kind = FAULT_NONE
            factor = 1.0
            if row is not None:
                spread = self.noise_cv[i] * (scale[i] if scale is not None else 1.0)
                factor = exp(spread * row[0][i])
                if row[1][i] < self.p_spike:
                    factor *= row[2][i]
                    kind = FAULT_SPIKE
                if row[3][i] < self.p_dropout:
                    kind = FAULT_DROPOUT
                value *= factor
            cut = False
            if value < low[i]:
                value, cut = low[i], True
            step = resolution[i]
            if step > 0.0:
                value = round(value / step) * step
            if value >= high[i]:  # the top of the range is not a value: it is the cut
                value, cut = high[i], True
            if kind == FAULT_DROPOUT:
                value, cut = float("nan"), False
            values[i] = value
            fault[i] = kind
            factors[i] = factor
            saturated[i] = cut
            any_saturated = any_saturated or cut
        return any_saturated


def quantize(value: float, resolution: float) -> float:
    """Value on the grid of a sensor resolution; unchanged without a resolution."""
    if resolution <= 0.0 or isnan(value):
        return value
    return round(value / resolution) * resolution
