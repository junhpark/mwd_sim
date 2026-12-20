"""Depth-interval aggregation (docs/PHYSICS.md §11.3, eq. L1).

The quasi-static engine works on steps of equal length along the hole, so a
length-weighted mean is a plain mean over the steps of an interval. Intervals are
half-open, ``[from_md_m, to_md_m)``; the last one of a hole may be shorter.
"""

from __future__ import annotations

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
