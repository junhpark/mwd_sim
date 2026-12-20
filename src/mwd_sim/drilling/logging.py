"""Interval averaging and time stamps (docs/v0/PHYSICS.md §6)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class RecordGroups:
    """Consecutive groups of ``samples_per_record`` simulation samples; the last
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
        """Index of the last sample of each group."""
        return self.starts + self.counts - 1

    def mean(self, values: np.ndarray) -> np.ndarray:
        return np.add.reduceat(np.asarray(values, dtype=float), self.starts) / self.counts

    def nanmean(self, values: np.ndarray) -> np.ndarray:
        """Mean over finite samples; NaN for groups without any."""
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


def elapsed_time_s(
    pr_m_per_s: np.ndarray, dz_m: float, extra_s: np.ndarray | None = None
) -> np.ndarray:
    """Time since the start of the hole at the end of each sample.

    ``dt = dz / PR`` is accumulated along the hole (§6). Samples with zero
    penetration rate take no drilling time of their own; pauses such as rod changes
    are passed in ``extra_s``.
    """
    pr = np.asarray(pr_m_per_s, dtype=float)
    dt = np.divide(dz_m, pr, out=np.zeros(pr.shape), where=pr > 0)
    if extra_s is not None:
        dt = dt + extra_s
    return np.cumsum(dt)
