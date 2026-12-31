"""Quality bits (docs/DATA_CONTRACT.md §6) and the rules that set them from a log.

The bits come from ``data/quality_bits.csv``. The functions here use measured columns
only, so the simulator's logger and the checker (``mwd-sim check``) share them.
"""

from __future__ import annotations

from enum import IntFlag

import numpy as np
import pandas as pd

from mwd_sim.data import load_table

_ROWS = load_table("quality_bits")
QualityBit = IntFlag("QualityBit", {row["name"].upper(): int(row["bit"]) for row in _ROWS})
BIT_NAMES: dict[int, str] = {int(row["bit"]): row["name"] for row in _ROWS}
LOGGER_BITS: tuple[int, ...] = tuple(int(r["bit"]) for r in _ROWS if r["set_by"] == "logger")
CONSUMER_BITS: tuple[int, ...] = tuple(int(r["bit"]) for r in _ROWS if r["set_by"] == "consumer")
# Bits that the checker can decide from the measured tables alone.
CHECKABLE_BITS: tuple[int, ...] = (1, 2, 4, 8, 16, 256, 1024)
QFRAC_COLUMNS: tuple[str, ...] = tuple(f"qfrac_{BIT_NAMES[bit]}" for bit in LOGGER_BITS)

LONG_GAP_INTERVALS = 3  # consecutive blank depth intervals of one channel
_LENGTH_TOL = 1e-6


def qfrac_column(bit: int) -> str:
    return f"qfrac_{BIT_NAMES[bit]}"


def long_runs(flags: np.ndarray, groups: np.ndarray, min_length: int) -> np.ndarray:
    """Mark the members of runs of at least ``min_length`` consecutive true flags.

    ``groups`` labels the rows (for example by hole); a run does not cross a change
    of label.
    """
    flags = np.asarray(flags, dtype=bool)
    n = len(flags)
    if n == 0:
        return flags.copy()
    groups = np.asarray(groups)
    new_run = np.ones(n, dtype=bool)
    new_run[1:] = (flags[1:] != flags[:-1]) | (groups[1:] != groups[:-1])
    run_id = np.cumsum(new_run) - 1
    run_length = np.bincount(run_id)[run_id]
    return flags & (run_length >= min_length)


def non_drilling_fraction(interval: pd.DataFrame) -> np.ndarray:
    """Share of each depth interval without new penetration (bit 4).

    With a total time (``t_total_s``, time-domain engine) it is the share of the time
    that was not valid drilling time, ``1 − t_valid_s / t_total_s``. Without it, it is
    the share of the interval length without new penetration.
    """
    span = (interval["to_md_m"] - interval["from_md_m"]).to_numpy(dtype=float)
    new = interval["new_length_m"].to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        fraction = np.where(span > 0, 1.0 - new / span, 0.0)
    fraction = np.nan_to_num(fraction, nan=1.0)
    if {"t_total_s", "t_valid_s"} <= set(interval.columns):
        total = interval["t_total_s"].to_numpy(dtype=float)
        valid = np.nan_to_num(interval["t_valid_s"].to_numpy(dtype=float), nan=0.0)
        with np.errstate(divide="ignore", invalid="ignore"):
            timed = np.where(total > 0, 1.0 - valid / total, 0.0)
        fraction = np.where(np.isfinite(total), timed, fraction)
    return np.where(fraction > _LENGTH_TOL, np.clip(fraction, 0.0, 1.0), 0.0)


def saturated(
    interval: pd.DataFrame, ranges: dict[str, dict[str, tuple[float, float]]]
) -> np.ndarray:
    """Intervals with a channel at or above the top of its sensor range (bit 16).

    ``ranges`` maps ``config_id`` to the range of each channel in the stored unit.
    """
    out = np.zeros(len(interval), dtype=bool)
    config = interval["config_id"].to_numpy()
    for config_id, channels in ranges.items():
        rows = config == config_id
        if not rows.any():
            continue
        for name, (_, high) in channels.items():
            if name in interval.columns:
                # ``na_value``: a blank of a nullable integer column (pandas before 2.2).
                values = interval[name].to_numpy(dtype=float, na_value=np.nan)
                out |= rows & (values >= high)
    return out


def long_gap(interval: pd.DataFrame, channels: list[str]) -> np.ndarray:
    """Intervals inside a run of blank values of one channel (bit 256).

    A channel that a configuration never records is not a gap: only configurations
    with at least one value in the channel are looked at.
    """
    out = np.zeros(len(interval), dtype=bool)
    if len(interval) == 0:
        return out
    hole = interval["hole_id"].to_numpy()
    config = interval["config_id"]
    for name in channels:
        if name not in interval.columns:
            continue
        blank = interval[name].isna()
        recorded = (~blank).groupby(config).transform("any").to_numpy()
        out |= long_runs(blank.to_numpy() & recorded, hole, LONG_GAP_INTERVALS)
    return out


def position_uncertain(interval: pd.DataFrame, surveyed_holes: set[str]) -> np.ndarray:
    """Intervals without coordinates or of a hole without any survey (bit 1024)."""
    no_xyz = interval[["e_m", "n_m", "u_m"]].isna().any(axis=1).to_numpy()
    return no_xyz | ~interval["hole_id"].isin(surveyed_holes).to_numpy()


def combine(fractions: dict[int, np.ndarray], n: int) -> np.ndarray:
    """Quality word of each interval: OR of the bits whose fraction is above zero."""
    quality = np.zeros(n, dtype=np.int64)
    for bit, fraction in fractions.items():
        quality |= np.where(np.asarray(fraction) > 0, bit, 0).astype(np.int64)
    return quality
