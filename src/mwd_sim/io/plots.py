"""Check plots from the tables of the data contract: vertical section, hole logs, plan
view and, for a run with a time log, the time log of a hole.

The plots read a run in contract form (``RunResult`` of the engine or ``RunData`` of
the reader). Stored values are SI; axes are drawn in field units (bar, m/min, kN).
Measured channels and truth values are drawn in different colours.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import patheffects
from matplotlib.axes import Axes
from matplotlib.colors import LinearSegmentedColormap, ListedColormap
from matplotlib.lines import Line2D
from mpl_toolkits.axes_grid1 import make_axes_locatable

from mwd_sim import units
from mwd_sim.conventions import tangent
from mwd_sim.geology.grid import RockGrid
from mwd_sim.measurement.channels import field_unit

matplotlib.use("Agg")  # file output only; no display needed

# Ink and chrome.
INK = "#191919"
INK_SECONDARY = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SURFACE = "#ffffff"
SERIES = "#257de0"
VOID_FILL = "#c2c2c2"
# One-hue sequential ramp, light to dark.
SEQUENTIAL = LinearSegmentedColormap.from_list(
    "mwd_blue",
    ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"],
)
RIG_MARKERS = ("o", "s", "^", "D", "v", "P")
SERIES_2 = "#f47230"  # second categorical slot: the trusted bottom on the depth track
# Fills of the state band: drilling, other states that make new depth, the rest.
# The name is written on every segment, so the fill only groups the states.
STATE_DRILL = "#9dc8f7"
STATE_NEW_DEPTH = "#cce3fd"
STATE_OTHER = "#e7e7e7"
NEW_DEPTH_STATES = ("COLLAR", "LIMIT", "REAM")

# Tracks of a time log, in order: channel, label, command column, truth column.
TIME_TRACKS: tuple[tuple[str, str, str | None, str | None], ...] = (
    ("p_feed_A", "Feed pressure", "feed_cmd", None),
    ("rpm", "Rotation speed", "rpm_cmd", None),
    ("p_rot_in", "Rotation pressure", None, None),
    ("p_perc", "Percussion pressure", None, None),
    ("air_p", "Air pressure", None, None),
    ("rop_m_s", "Penetration rate", None, "rop_true_m_s"),
)

# Tracks of a hole log, in order: channel, label, truth column drawn on top of it.
TRACKS: tuple[tuple[str, str, str | None], ...] = (
    ("rop_m_s", "Penetration rate", "rop_true_m_s"),
    ("p_perc", "Percussion pressure", None),
    ("p_feed_A", "Feed pressure", None),
    ("p_rot_in", "Rotation pressure", None),
    ("rpm", "Rotation speed", None),
    ("p_damp", "Damping pressure", None),
    ("air_p", "Air pressure", None),
    ("freq_hz", "Blow frequency", None),
    ("wob_N", "Bit force", "wob_true_N"),
    ("torque_bit_Nm", "Bit torque", "torque_bit_true_Nm"),
)


class Run(Protocol):
    """What the plots need: the tables of a run and, if known, the rock grid."""

    name: str
    log: dict[str, pd.DataFrame]
    truth: dict[str, pd.DataFrame]
    grid: RockGrid | None


@dataclass(frozen=True)
class _HoleLine:
    hole_id: str
    config_id: str
    collar: np.ndarray
    toe: np.ndarray
    direction: np.ndarray


def _hole_lines(run: Run) -> list[_HoleLine]:
    """Planned hole lines from the ``hole`` table (eq. T1)."""
    lines = []
    for row in run.log["hole"].itertuples(index=False):
        collar = np.array([row.collar_e_m, row.collar_n_m, row.collar_u_m], dtype=float)
        direction = tangent(row.plan_theta_deg, row.plan_az_deg)
        lines.append(
            _HoleLine(
                row.hole_id,
                row.config_id,
                collar,
                collar + row.plan_length_m * direction,
                direction,
            )
        )
    return lines


_STYLE = {
    "font.family": "sans-serif",
    "font.size": 9,
    "text.color": INK,
    "axes.edgecolor": AXIS,
    "axes.labelcolor": INK_SECONDARY,
    "axes.titlecolor": INK,
    "axes.titlesize": 10,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "axes.linewidth": 0.8,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "xtick.color": INK_SECONDARY,
    "ytick.color": INK_SECONDARY,
    "grid.color": GRID,
    "grid.linewidth": 0.8,
    "figure.facecolor": SURFACE,
    "axes.facecolor": SURFACE,
    "savefig.facecolor": SURFACE,
    "legend.frameon": False,
}
_DPI = 150


def _save(fig: plt.Figure, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=_DPI, bbox_inches="tight")
    plt.close(fig)
    return path


def _colorbar(fig: plt.Figure, ax: Axes, mappable: object, label: str) -> None:
    """Colour scale as tall as the plot it belongs to."""
    cax = make_axes_locatable(ax).append_axes("right", size=0.18, pad=0.15)
    colorbar = fig.colorbar(mappable, cax=cax)
    colorbar.set_label(label)
    colorbar.outline.set_visible(False)


def _edges(centers: np.ndarray) -> np.ndarray:
    step = centers[1] - centers[0] if len(centers) > 1 else 1.0
    return np.concatenate([centers - step / 2.0, [centers[-1] + step / 2.0]])


def _section_plane(run: Run) -> tuple[str, str, float, list[_HoleLine]]:
    """Pick the vertical plane through a line of holes.

    Returns the section axis, the horizontal axis of the plot, the plane position
    and the holes lying in the plane. The plane is parallel to the horizontal
    direction of the holes (east for vertical holes) and passes through the middle
    line of collars.
    """
    holes = _hole_lines(run)
    dx, dy, _ = holes[0].direction
    axis, horizontal = ("y", "x") if abs(dx) >= abs(dy) else ("x", "y")
    index = "xyz".index(axis)
    positions = sorted({round(float(h.collar[index]), 6) for h in holes})
    position = positions[len(positions) // 2]
    group = [h for h in holes if round(float(h.collar[index]), 6) == position]
    return axis, horizontal, position, group


def plot_section(run: Run, path: Path) -> Path:
    """Vertical section of rock strength through a line of holes, with the holes drawn on it."""
    axis, horizontal, position, group = _section_plane(run)
    if run.grid is None:
        raise ValueError("the section plot needs the rock grid (truth/geology.npz)")
    section = run.grid.section(axis, position)
    h_centers, z_centers = section[f"{horizontal}_m"], section["z_m"]
    ucs_mpa = units.pa_to_mpa(section["ucs_pa"])
    width, height = np.ptp(_edges(h_centers)), np.ptp(_edges(z_centers))
    fig_width = 11.0
    fig_height = float(np.clip(fig_width * height / width, 2.6, 7.5)) + 1.0

    with plt.rc_context(_STYLE):
        fig, ax = plt.subplots(figsize=(fig_width, fig_height))
        mesh = ax.pcolormesh(
            _edges(h_centers), _edges(z_centers), ucs_mpa.T, cmap=SEQUENTIAL, rasterized=True
        )
        if section["is_void"].any():
            ax.pcolormesh(
                _edges(h_centers),
                _edges(z_centers),
                np.ma.masked_where(~section["is_void"].T, section["is_void"].T),
                cmap=ListedColormap([VOID_FILL]),
                rasterized=True,
            )
        n_units = len(run.grid.unit_names)
        drew_boundaries = n_units > 1 and np.ptp(section["unit_id"]) > 0
        if drew_boundaries:
            ax.contour(
                h_centers,
                z_centers,
                section["unit_id"].T,
                levels=np.arange(n_units - 1) + 0.5,
                colors=SURFACE,
                linewidths=1.2,
            )
        h_index = "xyz".index(horizontal)
        for hole in group:
            start, end = hole.collar, hole.toe
            ax.plot(
                [start[h_index], end[h_index]],
                [start[2], end[2]],
                color=INK,
                linewidth=1.0,
                solid_capstyle="round",
            )
        ax.plot(
            [h.collar[h_index] for h in group],
            [h.collar[2] for h in group],
            linestyle="none",
            marker="o",
            markersize=4.5,
            markerfacecolor=INK,
            markeredgecolor=SURFACE,
            markeredgewidth=1.0,
            clip_on=False,
            zorder=3,
        )
        handles = [
            Line2D([], [], color=INK, linewidth=1.0, marker="o", markersize=4.5, label="Hole"),
        ]
        if drew_boundaries:
            outlined = [
                patheffects.Stroke(linewidth=2.6, foreground=INK_SECONDARY),
                patheffects.Normal(),
            ]
            handles.append(
                Line2D(
                    [],
                    [],
                    color=SURFACE,
                    linewidth=1.2,
                    path_effects=outlined,
                    label="Unit boundary",
                )
            )
        if section["is_void"].any():
            handles.append(
                Line2D([], [], linestyle="none", marker="s", color=VOID_FILL, label="Void")
            )
        ax.legend(
            handles=handles, loc="lower left", bbox_to_anchor=(0, 1.0), ncols=3, borderaxespad=0.3
        )
        ax.set_aspect("equal")
        ax.set_xlabel(f"{horizontal} (m)")
        ax.set_ylabel("z, elevation (m)")
        ax.set_title(
            f"{run.name}: rock strength, vertical section at {axis} = {position:g} m",
            pad=22,
        )
        _colorbar(fig, ax, mesh, "UCS (MPa)")
        return _save(fig, path)


def _robust_limit(values: np.ndarray) -> float:
    """Upper axis limit that ignores sensor spikes."""
    finite = values[np.isfinite(values)]
    if len(finite) == 0:
        return 1.0
    high = float(np.percentile(finite, 99.0))
    return 1.25 * high if high > 0 else 1.0


def _field(name: str, values: Any) -> tuple[np.ndarray, str]:
    """Values of a channel in its field unit and the name of that unit."""
    unit, factor, offset = field_unit(name)
    return np.asarray(values, dtype=float) * factor + offset, unit


def plot_hole_log(run: Run, hole_id: str, path: Path) -> Path:
    """Log of one hole: one track per channel against depth, in field units.

    Measured values are drawn in colour; where the run has truth tables, the values
    before the sensor model are drawn in black on the same track, and the last track
    shows the true strength with the rock units.
    """
    interval = run.log["interval"]
    log = interval[interval["hole_id"] == hole_id]
    if log.empty:
        raise ValueError(f"no records for hole {hole_id!r}")
    truth = None
    if "interval_truth" in run.truth:
        truth = run.truth["interval_truth"].loc[log.index]
    tracks = [t for t in TRACKS if t[0] in log.columns and log[t[0]].notna().any()]
    depth = ((log["from_md_m"] + log["to_md_m"]) / 2.0).to_numpy()
    step = float((log["to_md_m"] - log["from_md_m"]).iloc[0])
    boundaries = np.array([])
    in_void = np.zeros(len(depth), dtype=bool)
    if truth is not None:
        unit_name = truth["unit_name"].to_numpy()
        change = np.flatnonzero(unit_name[1:] != unit_name[:-1]) + 1
        boundaries = (depth[change - 1] + depth[change]) / 2.0
        spans = np.concatenate([[depth[0]], boundaries, [depth[-1]]])
        in_void = truth["void_frac"].to_numpy() >= 0.5

    n_axes = len(tracks) + (truth is not None)
    with plt.rc_context(_STYLE):
        fig, axes = plt.subplots(1, n_axes, figsize=(1.9 * n_axes + 0.6, 7.0), sharey=True)
        axes = np.atleast_1d(axes)
        legend_done = False
        for ax, (column, label, truth_column) in zip(axes, tracks, strict=False):
            values, unit = _field(column, log[column])
            ax.plot(values, depth, color=SERIES, linewidth=1.0, label="Measured")
            limit = _robust_limit(values)
            if truth is not None and truth_column and truth[truth_column].notna().any():
                true_values, _ = _field(column, truth[truth_column])
                ax.plot(true_values, depth, color=INK, linewidth=1.0, label="Truth")
                limit = max(limit, _robust_limit(true_values))
                if not legend_done:
                    ax.legend(
                        loc="lower left", bbox_to_anchor=(0, 1.0), borderaxespad=0.2, fontsize=8
                    )
                    legend_done = True
            ax.set_xlim(0, limit)
            ax.set_xlabel(f"{label}\n({unit})")
        if truth is not None:
            ucs_ax: Axes = axes[-1]
            ucs = truth["ucs_MPa"].to_numpy()
            ucs_ax.plot(ucs, depth, color=INK, linewidth=1.0)
            ucs_ax.set_xlim(0, 1.25 * float(np.nanmax(ucs)))
            ucs_ax.set_xlabel("True UCS\n(MPa)")
            for start, end, name in zip(
                spans[:-1], spans[1:], unit_name[np.r_[0, change]], strict=True
            ):
                ucs_ax.text(
                    0.96,
                    (start + end) / 2.0,
                    name,
                    transform=ucs_ax.get_yaxis_transform(),
                    ha="right",
                    va="center",
                    color=INK_SECONDARY,
                    fontsize=8,
                )
            if in_void.any():
                ucs_ax.text(
                    0.04,
                    float(depth[in_void].mean()),
                    "void",
                    transform=ucs_ax.get_yaxis_transform(),
                    ha="left",
                    va="center",
                    color=INK_SECONDARY,
                    fontsize=8,
                )
        for ax in axes[1:]:
            ax.tick_params(left=False)
        for ax in axes:
            ax.grid(axis="x")
            ax.set_axisbelow(True)
            ax.xaxis.set_major_locator(plt.MaxNLocator(3))
            for boundary in boundaries:
                ax.axhline(boundary, color=AXIS, linewidth=0.8)
            if in_void.any():
                void_depth = depth[in_void]
                ax.axhspan(void_depth.min(), void_depth.max(), color=VOID_FILL, alpha=0.35, lw=0)
        axes[0].set_ylim(depth[-1] + step / 2.0, 0.0)
        axes[0].set_ylabel("Depth along the hole (m)")
        config_id = log["config_id"].iloc[0]
        run_id = log["run_id"].iloc[0]
        fig.tight_layout(rect=(0, 0, 1, 0.97))
        fig.text(
            0.02,
            0.995,
            f"{run.name}: hole {hole_id} (configuration {config_id}, bit run {run_id})",
            ha="left",
            va="top",
            fontsize=10,
            fontweight="bold",
        )
        return _save(fig, path)


def plot_plan(run: Run, path: Path) -> Path:
    """Mean penetration rate of each hole at its collar position.

    Holes that point mostly downward are shown in plan (x, y); near-horizontal
    holes are shown looking at the face (across, z).
    """
    interval = run.log["interval"]
    if "interval_truth" in run.truth:
        rate = run.truth["interval_truth"]["rop_true_m_s"]
        colour_label = "Mean penetration rate before noise (m/min)"
    else:
        rate = interval["rop_m_s"]
        colour_label = "Mean measured penetration rate (m/min)"
    mean_pr = (rate * units.S_PER_MIN).groupby(interval["hole_id"]).mean()
    holes = _hole_lines(run)
    collars = np.array([h.collar for h in holes])
    direction = holes[0].direction
    if abs(direction[2]) >= 0.7:
        h, v = collars[:, 0], collars[:, 1]
        labels = ("x (m)", "y (m)")
        title = "mean penetration rate per hole, plan view"
    else:
        across = np.array([-direction[1], direction[0], 0.0])
        across = across / np.linalg.norm(across)
        h, v = collars @ across, collars[:, 2]
        aligned = {(1.0, 0.0): "x (m)", (0.0, 1.0): "y (m)"}.get(
            (round(float(across[0]), 9), round(float(across[1]), 9))
        )
        labels = (aligned or "Distance across the face (m)", "z, elevation (m)")
        title = "mean penetration rate per hole, view along the holes"
    values = mean_pr.reindex([hole.hole_id for hole in holes]).to_numpy()
    rig_ids = list(dict.fromkeys(hole.config_id for hole in holes))
    span_h, span_v = max(np.ptp(h), 1.0), max(np.ptp(v), 1.0)
    fig_width = 9.0
    fig_height = float(np.clip(fig_width * span_v / span_h, 3.0, 8.0)) + 0.8

    with plt.rc_context(_STYLE):
        fig, ax = plt.subplots(figsize=(fig_width, fig_height))
        scatter = None
        for i, rig_id in enumerate(rig_ids):
            mask = np.array([hole.config_id == rig_id for hole in holes])
            if not mask.any():
                continue
            scatter = ax.scatter(
                h[mask],
                v[mask],
                c=values[mask],
                cmap=SEQUENTIAL,
                vmin=float(np.nanmin(values)),
                vmax=float(np.nanmax(values)),
                marker=RIG_MARKERS[i % len(RIG_MARKERS)],
                s=90,
                edgecolors=INK_SECONDARY,
                linewidths=0.6,
                zorder=3,
            )
        handles = [
            Line2D(
                [],
                [],
                linestyle="none",
                marker=RIG_MARKERS[i % len(RIG_MARKERS)],
                markersize=8,
                markerfacecolor=SURFACE,
                markeredgecolor=INK_SECONDARY,
                label=f"Configuration {rig_id}",
            )
            for i, rig_id in enumerate(rig_ids)
        ]
        ax.legend(
            handles=handles,
            loc="lower left",
            bbox_to_anchor=(0, 1.0),
            ncols=len(handles),
            borderaxespad=0.3,
        )
        ax.set_aspect("equal")
        ax.margins(0.08)
        ax.grid(True)
        ax.set_axisbelow(True)
        ax.set_xlabel(labels[0])
        ax.set_ylabel(labels[1])
        ax.set_title(f"{run.name}: {title}", pad=22)
        if scatter is not None:
            _colorbar(fig, ax, scatter, colour_label)
        return _save(fig, path)


def _state_runs(t: np.ndarray, state: np.ndarray) -> list[tuple[float, float, str]]:
    """Runs of one state in a time log: start, end and name."""
    change = np.flatnonzero(state[1:] != state[:-1]) + 1
    starts = np.r_[0, change]
    ends = np.r_[change, len(state)] - 1
    period = float(np.median(np.diff(t))) if len(t) > 1 else 0.0
    return [
        (float(t[a]) - period, float(t[b]), str(state[a]))
        for a, b in zip(starts, ends, strict=True)
    ]


def _track_title(ax: Axes, text: str) -> None:
    """Name of a track, above its left end."""
    ax.text(
        0.0, 1.04, text, transform=ax.transAxes, ha="left", va="bottom", fontsize=8,
        color=INK_SECONDARY,
    )  # fmt: skip


def plot_time_log(run: Run, hole_id: str, path: Path) -> Path:
    """Time log of one hole: the events, a band of the operating states and one track
    per channel against time, in field units.

    Measured values are drawn in colour, commands dashed in black on top of them and,
    where the run has truth tables, true values as a solid black line. The depth track
    shows the depth sensor, the trusted bottom of the logger and the true hole bottom.
    """
    sample = run.log.get("sample")
    if sample is None or not (sample["hole_id"] == hole_id).any():
        raise ValueError(f"no time log for hole {hole_id!r}")
    log = sample[sample["hole_id"] == hole_id]
    truth = None
    if "sample_truth" in run.truth:
        truth = run.truth["sample_truth"].loc[log.index]
    t = log["t_s"].to_numpy(dtype=float)
    state = None
    if "state" in log.columns and log["state"].notna().any():
        state = log["state"].to_numpy(dtype=object)
    elif truth is not None and "state_true" in truth.columns:
        state = truth["state_true"].to_numpy(dtype=object)
    tracks = [k for k in TIME_TRACKS if k[0] in log.columns and log[k[0]].notna().any()]
    events = run.log["event"]
    events = events[(events["hole_id"] == hole_id) & (events["type"] != "end")]

    heights = [0.55 if len(events) else 0.01, 0.3 if state is not None else 0.01, 1.5]
    heights += [1.0] * len(tracks)
    with plt.rc_context(_STYLE):
        fig, axes = plt.subplots(
            len(heights),
            1,
            figsize=(10.0, 1.2 + 1.36 * sum(heights)),
            sharex=True,
            gridspec_kw={"height_ratios": heights, "hspace": 0.36},
        )
        height = fig.get_figheight()
        fig.subplots_adjust(top=1.0 - 0.68 / height, bottom=0.5 / height, left=0.07, right=0.985)
        event_ax, state_ax, depth_ax = axes[0], axes[1], axes[2]
        for ax in (event_ax, state_ax):
            ax.set_ylim(0.0, 1.0)
            ax.set_yticks([])
            for side in ("left", "bottom"):
                ax.spines[side].set_visible(False)
            ax.tick_params(bottom=False)

        # Events: a tick where each starts, a bar while it lasts, its name beside it.
        lanes = (0.08, 0.40, 0.72)
        for k, event in enumerate(events.itertuples(index=False)):
            y = lanes[k % len(lanes)]
            event_ax.plot(
                [event.t_start_s, event.t_end_s], [y, y], color=INK_SECONDARY, linewidth=2.0,
                solid_capstyle="butt",
            )  # fmt: skip
            event_ax.plot([event.t_start_s], [y], marker="|", color=INK, markersize=7)
            event_ax.annotate(
                str(event.type),
                (event.t_end_s, y),
                xytext=(3, 0),
                textcoords="offset points",
                va="center",
                fontsize=7.5,
                color=INK,
            )
            for ax in axes[2:]:
                ax.axvline(event.t_start_s, color=AXIS, linewidth=0.8, zorder=0)
        if len(events):
            _track_title(event_ax, "Events")

        if state is not None:
            span = t[-1] - t[0] if len(t) > 1 else 1.0
            for start, end, name in _state_runs(t, state):
                fill = (
                    STATE_DRILL
                    if name == "DRILL"
                    else STATE_NEW_DEPTH
                    if name in NEW_DEPTH_STATES
                    else STATE_OTHER
                )
                state_ax.axvspan(start, end, facecolor=fill, edgecolor=SURFACE, linewidth=1.5)
                if (end - start) / span > 0.012 * len(name):  # wide enough for its name
                    state_ax.text(
                        (start + end) / 2.0, 0.5, name, ha="center", va="center", fontsize=7,
                        color=INK, clip_on=True,
                    )  # fmt: skip
            _track_title(state_ax, "Operating state")

        # Depth: what the sensor reads, what the logger trusts, where the bottom is.
        depth_ax.plot(t, log["md_m"], color=SERIES, linewidth=1.2, label="Depth sensor (md_m)")
        depth_ax.plot(
            t, log["bottom_m"], color=SERIES_2, linewidth=1.2, label="Trusted bottom (bottom_m)"
        )
        if truth is not None and "h_bottom_m" in truth.columns:
            depth_ax.plot(
                t, truth["h_bottom_m"], color=INK, linewidth=1.0, label="True hole bottom"
            )
        depth_ax.invert_yaxis()
        _track_title(depth_ax, "Depth along the hole (m)")
        depth_ax.legend(
            loc="lower right", bbox_to_anchor=(1.0, 1.0), fontsize=7.5, ncols=3, borderaxespad=0.1
        )

        roles: dict[str, Line2D] = {}
        for ax, (column, label, command, truth_column) in zip(axes[3:], tracks, strict=True):
            values, unit = _field(column, log[column])
            limit = _robust_limit(values)
            (roles["Measured"],) = ax.plot(t, values, color=SERIES, linewidth=1.0)
            if command is not None and command in log.columns:
                # Drawn on top of the measured line, which follows it closely.
                wanted, _ = _field(column, log[command])
                (roles["Command"],) = ax.plot(
                    t, wanted, color=INK, linewidth=1.1, linestyle=(0, (4, 3)), zorder=3
                )
                limit = max(limit, _robust_limit(wanted))
            if truth is not None and truth_column and truth_column in truth.columns:
                true_values, _ = _field(column, truth[truth_column])
                (roles["Truth"],) = ax.plot(t, true_values, color=INK, linewidth=0.9)
                limit = max(limit, _robust_limit(true_values))
            ax.set_ylim(0.0, limit)
            _track_title(ax, f"{label} ({unit})")
            ax.yaxis.set_major_locator(plt.MaxNLocator(3))
        for ax in axes[2:]:
            ax.grid(axis="y")
            ax.set_axisbelow(True)
        axes[-1].set_xlabel("Time on the clock of the configuration (s)")
        axes[-1].set_xlim(t[0], t[-1])
        order = [name for name in ("Command", "Measured", "Truth") if name in roles]
        fig.legend(
            [roles[name] for name in order],
            [f"{name} (dashed)" if name == "Command" else name for name in order],
            loc="upper right",
            bbox_to_anchor=(0.985, 1.0),
            ncols=len(order),
            fontsize=8,
            borderaxespad=0.3,
        )
        config_id = run.log["hole"].set_index("hole_id").loc[hole_id, "config_id"]
        fig.suptitle(
            f"{run.name}: time log of hole {hole_id} (configuration {config_id})",
            x=0.07,
            y=1.0 - 0.1 / height,
            ha="left",
            va="top",
            fontsize=10,
            fontweight="bold",
        )
        return _save(fig, path)


def select_hole_ids(run: Run, max_holes: int) -> list[str]:
    """Up to ``max_holes`` hole ids spread evenly over the pattern."""
    ids = run.log["hole"]["hole_id"].tolist()
    if max_holes <= 0 or not ids:
        return []
    if len(ids) <= max_holes:
        return ids
    picks = np.unique(np.linspace(0, len(ids) - 1, max_holes).round().astype(int))
    return [ids[i] for i in picks]


def write_plots(run: Run, plot_dir: str | Path, max_hole_logs: int | None = None) -> list[Path]:
    """Write the section, the plan view and a few hole logs (and their time logs, if
    the run has one); return the files written.

    The section needs the rock grid and is left out for a run without truth data; the
    section and the plan view need the planned hole lines and are left out for a log
    without them (an imported log). ``max_hole_logs`` defaults to
    ``output.max_hole_logs`` of the scenario, or 6.
    """
    plot_dir = Path(plot_dir)
    if max_hole_logs is None:
        scenario = getattr(run, "scenario", None)
        max_hole_logs = scenario.output.max_hole_logs if scenario is not None else 6
    written = []
    geometry = ["collar_e_m", "collar_n_m", "collar_u_m", "plan_theta_deg", "plan_length_m"]
    located = bool(run.log["hole"][geometry].notna().all(axis=None))
    if run.grid is not None and located:
        written.append(plot_section(run, plot_dir / "section.png"))
    if located:
        written.append(plot_plan(run, plot_dir / "plan.png"))
    sample = run.log.get("sample")
    timed = set() if sample is None else set(sample["hole_id"])
    for hole_id in select_hole_ids(run, max_hole_logs):
        written.append(plot_hole_log(run, hole_id, plot_dir / f"hole_{hole_id}.png"))
        if hole_id in timed:
            written.append(plot_time_log(run, hole_id, plot_dir / f"time_{hole_id}.png"))
    return written


__all__ = [
    "plot_hole_log",
    "plot_plan",
    "plot_section",
    "plot_time_log",
    "select_hole_ids",
    "write_plots",
]
