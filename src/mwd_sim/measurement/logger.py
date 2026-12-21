"""Depth-interval aggregation (docs/PHYSICS.md §11.3, eq. L1).

The quasi-static engine works on steps of equal length along the hole, so a
length-weighted mean is a plain mean over the steps of an interval
(:class:`RecordGroups`). The time-domain engine makes the depth log from time samples
(:class:`DepthTracker`, :class:`DepthAggregator`). Intervals are half-open,
``[from_md_m, to_md_m)``; the last one of a hole may be shorter.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class RecordGroups:
    """Consecutive groups of ``samples_per_record`` simulation steps; the last
    group may be shorter."""

    starts: np.ndarray
    counts: np.ndarray

    @classmethod
    def build(cls, n_samples: int, samples_per_record: int) -> RecordGroups:
        starts = np.arange(0, n_samples, samples_per_record)
        counts = np.diff(np.append(starts, n_samples))
        return cls(starts=starts, counts=counts)

    def __len__(self) -> int:
        return len(self.starts)

    @property
    def last(self) -> np.ndarray:
        """Index of the last step of each group."""
        return self.starts + self.counts - 1

    def sum(self, values: np.ndarray) -> np.ndarray:
        return np.add.reduceat(np.asarray(values, dtype=float), self.starts)

    def mean(self, values: np.ndarray) -> np.ndarray:
        return self.sum(values) / self.counts

    def max(self, values: np.ndarray) -> np.ndarray:
        return np.maximum.reduceat(np.asarray(values), self.starts)

    def nanmean(self, values: np.ndarray) -> np.ndarray:
        """Mean over finite steps; NaN for groups without any."""
        values = np.asarray(values, dtype=float)
        finite = np.isfinite(values)
        total = np.add.reduceat(np.where(finite, values, 0.0), self.starts)
        count = np.add.reduceat(finite.astype(float), self.starts)
        return np.divide(total, count, out=np.full(len(self), np.nan), where=count > 0)

    def any(self, flags: np.ndarray) -> np.ndarray:
        return np.add.reduceat(np.asarray(flags, dtype=int), self.starts) > 0

    def majority(self, flags: np.ndarray) -> np.ndarray:
        return self.mean(np.asarray(flags, dtype=float)) >= 0.5

    def mode(self, labels: np.ndarray, n_labels: int) -> np.ndarray:
        """Most frequent integer label of each group (lowest label wins ties)."""
        one_hot = np.asarray(labels)[:, None] == np.arange(n_labels)[None, :]
        return np.add.reduceat(one_hot.astype(int), self.starts, axis=0).argmax(axis=1)


def step_time_s(rop_m_s: np.ndarray, dz_m: float) -> np.ndarray:
    """Drilling time of each step, ``dz / v``; zero where the bit does not advance."""
    rop = np.asarray(rop_m_s, dtype=float)
    return np.divide(dz_m, rop, out=np.zeros(rop.shape), where=rop > 0)


def elapsed_time_s(
    rop_m_s: np.ndarray, dz_m: float, extra_s: np.ndarray | None = None
) -> np.ndarray:
    """Time since the start of the hole at the end of each step.

    Steps with zero penetration rate take no drilling time of their own; pauses such
    as rod changes are passed in ``extra_s``.
    """
    dt = step_time_s(rop_m_s, dz_m)
    if extra_s is not None:
        dt = dt + extra_s
    return np.cumsum(dt)


def interval_rate_m_s(new_length_m: np.ndarray, valid_time_s: np.ndarray) -> np.ndarray:
    """Advance rate of a depth interval (eq. L1): new length / valid time.

    The mean of the step speeds would overweight the fast steps. An interval without
    new length has rate zero; new length without valid time is blank (NaN).
    """
    length = np.asarray(new_length_m, dtype=float)
    time = np.asarray(valid_time_s, dtype=float)
    blank = np.where(length > 0, np.nan, 0.0)
    return np.divide(length, time, out=blank, where=time > 0)


# ----------------------------------------------------- time samples -> depth intervals

_POSITION_TOL_M = 1.0e-9


class DepthTracker:
    """Trusted deepest new depth ``bottom_m`` from the depth sensor (docs/PHYSICS.md §11.4).

    A change of the measured depth between two samples that is larger than the bit can
    travel in one sample period is a depth jump: the tracker takes it out as an offset
    and keeps following the corrected depth, so that ``bottom_m`` stays continuous. The
    bottom only grows, and only in states in which new depth is made.
    """

    __slots__ = ("step_limit_m", "resolution_m", "bottom_m", "offset_m", "_last_md", "_last_step")

    def __init__(self, step_limit_m: float, resolution_m: float, bottom_m: float = 0.0) -> None:
        self.step_limit_m = step_limit_m
        self.resolution_m = resolution_m
        self.bottom_m = bottom_m
        self.offset_m = 0.0
        self._last_md: float | None = None
        self._last_step = 0.0

    def update(self, md_m: float, new_depth: bool) -> bool:
        """Take one sample of the measured depth. Returns True while the depth is in
        error (quality bit 2): from a jump until the offset it left is gone again."""
        if self._last_md is not None:
            step = md_m - self._last_md
            if abs(step) > self.step_limit_m:
                # Assume the bit kept moving as in the last good sample.
                self.offset_m += step - self._last_step
                if abs(self.offset_m) <= 2.0 * self.resolution_m:
                    self.offset_m = 0.0
            else:
                self._last_step = step
        self._last_md = md_m
        corrected = md_m - self.offset_m
        if new_depth and corrected > self.bottom_m:
            res = self.resolution_m
            self.bottom_m = round(corrected / res) * res if res > 0 else corrected
        return self.offset_m != 0.0

    @property
    def corrected_md_m(self) -> float:
        """Measured depth with the offset of the jumps removed."""
        return (self._last_md or 0.0) - self.offset_m


def depth_step_limit_m(feed_speed_max_m_s: float, period_s: float, resolution_m: float) -> float:
    """Largest change of the measured depth in one sample that is not a jump: one and a
    half times the distance at the feed speed limit, plus two counts of the sensor."""
    return 1.5 * feed_speed_max_m_s * period_s + 2.0 * resolution_m


def depth_jump_flags(md_m: np.ndarray, step_limit_m: float, resolution_m: float) -> np.ndarray:
    """Samples of one hole whose depth is in error, by the rule of :class:`DepthTracker`
    (the checker runs the logger's rule on a stored time log)."""
    tracker = DepthTracker(step_limit_m, resolution_m)
    return np.array([tracker.update(float(md), False) for md in md_m], dtype=bool)


class RepeatDetector:
    """Logger rule for a frozen channel (docs/DATA_CONTRACT.md §3.6, ``value_frozen``):
    a channel with noise shows the same value ``n_samples`` samples in a row.

    A channel counts as noisy at a value if its noise spread there is larger than its
    resolution; a value that the quantization alone would repeat (zero, a coarse
    resolution) is never frozen. Blank values end a run.
    """

    __slots__ = ("noise_cv", "resolution", "n_repeats", "last", "count", "t_start_s", "md_start_m")

    def __init__(
        self, noise_cv: Sequence[float], resolution: Sequence[float], n_samples: int
    ) -> None:
        n = len(noise_cv)
        self.noise_cv, self.resolution = list(noise_cv), list(resolution)
        self.n_repeats = max(1, n_samples - 1)
        self.last = [float("nan")] * n
        self.count = [0] * n
        self.t_start_s = [0.0] * n
        self.md_start_m = [0.0] * n

    def update(self, values: Sequence[float], t_s: float, md_m: float) -> None:
        """Take the values of one sample, written at ``t_s`` with the bottom at ``md_m``."""
        last, count = self.last, self.count
        for i, value in enumerate(values):
            if value == last[i] and self.noise_cv[i] * abs(value) > self.resolution[i]:
                count[i] += 1
            else:
                count[i] = 0
                last[i] = value
                self.t_start_s[i] = t_s
                self.md_start_m[i] = md_m

    def frozen(self, i: int) -> bool:
        return self.count[i] >= self.n_repeats


class IntervalRow:
    """Sums of one depth interval while samples are added to it."""

    __slots__ = (
        "index",
        "pass_id",
        "t_total_s",
        "t_valid_s",
        "new_length_m",
        "length_sum",
        "length_weight",
        "time_sum",
        "time_weight",
        "work_j",
        "work_missing",
        "work_lost_j",
        "quality",
        "bit_length_m",
        "bit_time_s",
        "state_time_s",
        "rod_count",
        "n_samples",
        "n_values",
        "n_missing",
        "truth",
    )

    def __init__(
        self, index: int, pass_id: int, n_channels: int, n_work: int, n_states: int, n_truth: int
    ) -> None:
        self.index = index
        self.pass_id = pass_id
        self.t_total_s = 0.0
        self.t_valid_s = 0.0
        self.new_length_m = 0.0
        self.length_sum = [0.0] * n_channels
        self.length_weight = [0.0] * n_channels
        self.time_sum = [0.0] * n_channels
        self.time_weight = [0.0] * n_channels
        self.work_j = [0.0] * n_work
        self.work_missing = [False] * n_work
        self.work_lost_j = 0.0
        self.quality = 0
        self.bit_length_m: dict[int, float] = {}
        self.bit_time_s: dict[int, float] = {}
        self.state_time_s = [0.0] * n_states
        self.rod_count = 0
        self.n_samples = 0
        self.n_values = 0
        self.n_missing = 0
        self.truth = [0.0] * n_truth

    def channel_mean(self, i: int) -> float:
        """Mean of a channel: weighted by new length, by time where nothing was drilled;
        NaN without any value."""
        if self.length_weight[i] > 0.0:
            return self.length_sum[i] / self.length_weight[i]
        if self.time_weight[i] > 0.0:
            return self.time_sum[i] / self.time_weight[i]
        return float("nan")

    def work(self, j: int) -> float:
        """Work of the drilling samples; NaN if an input was missing in one of them."""
        return float("nan") if self.work_missing[j] else self.work_j[j]

    def bit_fraction(self, bit: int) -> float:
        """Share of the interval under a quality bit: by new length; by time where the
        bit only showed while nothing was drilled, so that a bit of the quality word
        always has a share above zero."""
        if self.new_length_m > 0.0:
            share = self.bit_length_m.get(bit, 0.0) / self.new_length_m
            if share > 0.0:
                return min(1.0, share)
        if self.t_total_s > 0.0:
            return min(1.0, self.bit_time_s.get(bit, 0.0) / self.t_total_s)
        return 0.0

    def state_main(self) -> int:
        """Index of the state held longest (the first one wins ties)."""
        times = self.state_time_s
        return max(range(len(times)), key=lambda i: (times[i], -i))


class DepthAggregator:
    """Collects time samples into depth intervals ``[k·Δ, (k+1)·Δ)`` (eq. L1,
    docs/PHYSICS.md §11.3, docs/DATA_CONTRACT.md §3.7).

    - A sample that crosses an interval boundary is split by assuming a linear move.
    - A drilling sample adds its length to the new length and its period to the valid
      time; its works are summed. A sample without new depth only adds to the total
      time, and its work goes to the lost work.
    - Channel means are weighted by new length; an interval without new length uses
      time weights. Blank values are left out: nothing is interpolated.
    - A change of the pass starts a new row.

    ``truth`` values are sums over the sample period (the engine integrates them); they
    are split like the sample, which keeps measured and true rows one to one.
    """

    def __init__(
        self,
        interval_m: float,
        length_m: float,
        n_channels: int,
        n_work: int = 3,
        n_states: int = 1,
        n_truth: int = 0,
        bits: tuple[int, ...] = (),
        on_interval: Callable[[IntervalRow], None] | None = None,
        n_counted: int | None = None,
    ) -> None:
        """``n_counted``: how many of the first values of a sample are measured
        channels, counted for the share of blank values (all of them by default)."""
        self.interval_m = interval_m
        self.length_m = length_m
        self.n_counted = n_channels if n_counted is None else n_counted
        self.last_index = max(0, math.ceil(length_m / interval_m - 1e-9) - 1)
        self._shape = (n_channels, n_work, n_states, n_truth)
        self.bits = bits
        self.on_interval = on_interval
        self.rows: list[IntervalRow] = []
        self._open: IntervalRow | None = None

    def bounds(self, index: int) -> tuple[float, float]:
        """``from_md_m`` and ``to_md_m`` of an interval; the last one ends with the hole."""
        return index * self.interval_m, min((index + 1) * self.interval_m, self.length_m)

    def index_of(self, position_m: float) -> int:
        k = int((position_m + _POSITION_TOL_M) / self.interval_m)
        return min(max(k, 0), self.last_index)

    def _row(self, index: int, pass_id: int) -> IntervalRow:
        row = self._open
        if row is None or row.index != index or row.pass_id != pass_id:
            self.close()
            row = self._open = IntervalRow(index, pass_id, *self._shape)
        return row

    def close(self) -> None:
        """Close the open row. Call at the end of a hole."""
        row = self._open
        if row is not None:
            self.rows.append(row)
            self._open = None
            if self.on_interval is not None:
                self.on_interval(row)

    def add(
        self,
        pass_id: int,
        period_s: float,
        start_m: float,
        end_m: float,
        drilling: bool,
        values: Sequence[float],
        work_j: Sequence[float] = (),
        bits: int = 0,
        state: int = 0,
        rod_count: int = 0,
        truth: Sequence[float] = (),
    ) -> None:
        """Add one sample that moved the depth from ``start_m`` to ``end_m``.

        For a drilling sample the depth is the trusted bottom; for a pass through an
        already drilled depth it is the bit position. ``values`` are the channel values
        of the sample (NaN = blank), ``work_j`` its works (NaN = cannot be derived).
        """
        interval = self.interval_m
        k = self.index_of(start_m)
        span = end_m - start_m
        position = start_m
        last = self.last_index
        while True:
            edge = (k + 1) * interval
            final = span <= 0.0 or end_m <= edge + _POSITION_TOL_M or k >= last
            length = max(0.0, (end_m if final else edge) - position) if span > 0.0 else 0.0
            share = length / span if span > 0.0 else 1.0
            row = self._row(k, pass_id)
            time_s = share * period_s
            row.t_total_s += time_s
            weight_m = 0.0
            if drilling:
                row.t_valid_s += time_s
                row.new_length_m += length
                weight_m = length
                for j, work in enumerate(work_j):
                    if work != work:  # NaN
                        row.work_missing[j] = True
                    else:
                        row.work_j[j] += share * work
            else:
                for work in work_j:
                    if work == work:
                        row.work_lost_j += share * work
            for i, value in enumerate(values):
                if value != value:
                    continue
                row.length_sum[i] += weight_m * value
                row.length_weight[i] += weight_m
                row.time_sum[i] += time_s * value
                row.time_weight[i] += time_s
            if bits:
                row.quality |= bits
                for bit in self.bits:
                    if bits & bit:
                        row.bit_length_m[bit] = row.bit_length_m.get(bit, 0.0) + weight_m
                        row.bit_time_s[bit] = row.bit_time_s.get(bit, 0.0) + time_s
            row.state_time_s[state] += time_s
            if rod_count > row.rod_count:
                row.rod_count = rod_count
            for j, value in enumerate(truth):
                row.truth[j] += share * value
            if final:
                row.n_samples += 1
                row.n_values += self.n_counted
                for i in range(self.n_counted):
                    if values[i] != values[i]:
                        row.n_missing += 1
                return
            position = edge
            k += 1
