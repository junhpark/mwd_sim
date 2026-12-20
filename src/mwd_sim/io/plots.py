"""Check plots: vertical section, hole logs and plan view (docs/v0/PHASE1.md T6)."""

from __future__ import annotations

from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import patheffects
from matplotlib.axes import Axes
from matplotlib.colors import LinearSegmentedColormap, ListedColormap
from matplotlib.lines import Line2D
from mpl_toolkits.axes_grid1 import make_axes_locatable

from mwd_sim import units
from mwd_sim.config import BenchGridPattern
from mwd_sim.drilling.pattern import Hole
from mwd_sim.drilling.simulate import SimulationResult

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

CHANNEL_LABELS = {
    "pr_m_per_min": "Penetration rate\n(m/min)",
    "feed_force_kn": "Feed force\n(kN)",
    "rpm": "Rotation speed\n(rpm)",
    "torque_nm": "Torque\n(N·m)",
    "air_pressure_bar": "Air pressure\n(bar)",
    "percussion_pressure_bar": "Percussion pressure\n(bar)",
    "feed_pressure_bar": "Feed pressure\n(bar)",
    "rotation_pressure_bar": "Rotation pressure\n(bar)",
    "damping_pressure_bar": "Damping pressure\n(bar)",
}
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


def _section_plane(result: SimulationResult) -> tuple[str, str, float, list[Hole]]:
    """Pick the vertical plane through a line of holes.

    Returns the section axis, the horizontal axis of the plot, the plane position
    and the holes lying in the plane: the middle row of a bench pattern, or the
    middle column of a face pattern.
    """
    holes = result.holes
    if isinstance(result.scenario.pattern, BenchGridPattern):
        middle = sorted({h.row for h in holes})[len({h.row for h in holes}) // 2]
        group = [h for h in holes if h.row == middle]
    else:
        middle = sorted({h.col for h in holes})[len({h.col for h in holes}) // 2]
        group = [h for h in holes if h.col == middle]
    dx, dy, _ = group[0].direction
    axis, horizontal = ("y", "x") if abs(dx) >= abs(dy) else ("x", "y")
    index = "xyz".index(axis)
    position = float(np.median([h.collar_m[index] for h in group]))
    return axis, horizontal, position, group


def plot_section(result: SimulationResult, path: Path) -> Path:
    """Vertical section of rock strength through a line of holes, with the holes drawn on it."""
    axis, horizontal, position, group = _section_plane(result)
    section = result.grid.section(axis, position)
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
        n_units = len(result.grid.unit_names)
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
            start, end = hole.collar_m, hole.toe_m
            ax.plot(
                [start[h_index], end[h_index]],
                [start[2], end[2]],
                color=INK,
                linewidth=1.0,
                solid_capstyle="round",
            )
        ax.plot(
            [h.collar_m[h_index] for h in group],
            [h.collar_m[2] for h in group],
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
            f"{result.scenario.name}: rock strength, vertical section at {axis} = {position:g} m",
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


def plot_hole_log(result: SimulationResult, hole_id: str, path: Path) -> Path:
    """Log of one hole: one track per channel against depth, plus the true strength."""
    mwd = result.mwd[result.mwd["hole_id"] == hole_id]
    truth = result.truth.loc[mwd.index]
    if mwd.empty:
        raise ValueError(f"no records for hole {hole_id!r}")
    channels = [c for c in CHANNEL_LABELS if c in mwd.columns and mwd[c].notna().any()]
    depth = mwd["depth_m"].to_numpy()
    unit_name = truth["unit_name"].to_numpy()
    change = np.flatnonzero(unit_name[1:] != unit_name[:-1]) + 1
    boundaries = (depth[change - 1] + depth[change]) / 2.0
    spans = np.concatenate([[depth[0]], boundaries, [depth[-1]]])

    with plt.rc_context(_STYLE):
        fig, axes = plt.subplots(
            1, len(channels) + 1, figsize=(1.9 * (len(channels) + 1) + 0.6, 7.0), sharey=True
        )
        for ax, column in zip(axes, channels, strict=False):
            values = mwd[column].to_numpy()
            ax.plot(values, depth, color=SERIES, linewidth=1.0, label="Measured")
            if column == "pr_m_per_min":
                ax.plot(
                    truth["pr_true_m_per_min"],
                    depth,
                    color=INK,
                    linewidth=1.0,
                    label="Before noise",
                )
                ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), borderaxespad=0.2, fontsize=8)
            ax.set_xlim(0, _robust_limit(values))
            ax.set_xlabel(CHANNEL_LABELS[column])
        ucs_ax: Axes = axes[-1]
        ucs = truth["ucs_mpa"].to_numpy()
        ucs_ax.plot(ucs, depth, color=INK, linewidth=1.0)
        ucs_ax.set_xlim(0, 1.25 * float(np.nanmax(ucs)))
        ucs_ax.set_xlabel("True UCS\n(MPa)")
        in_void = truth["is_void"].to_numpy(dtype=bool)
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
        axes[0].set_ylim(depth[-1] + (depth[1] - depth[0]) / 2 if len(depth) > 1 else 1.0, 0.0)
        axes[0].set_ylabel("Depth (m)")
        rig_id = mwd["rig_id"].iloc[0]
        bit_id = mwd["bit_id"].iloc[0]
        fig.tight_layout(rect=(0, 0, 1, 0.97))
        fig.text(
            0.02,
            0.995,
            f"{result.scenario.name}: hole {hole_id} (rig {rig_id}, bit {bit_id})",
            ha="left",
            va="top",
            fontsize=10,
            fontweight="bold",
        )
        return _save(fig, path)


def plot_plan(result: SimulationResult, path: Path) -> Path:
    """Mean penetration rate of each hole at its collar position.

    Holes that point mostly downward are shown in plan (x, y); near-horizontal
    holes are shown looking at the face (across, z).
    """
    mean_pr = result.truth.groupby(result.mwd["hole_id"])["pr_true_m_per_min"].mean()
    holes = result.holes
    collars = np.array([h.collar_m for h in holes])
    direction = np.asarray(holes[0].direction)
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
    rig_ids = [rig.id for rig in result.scenario.rigs]
    span_h, span_v = max(np.ptp(h), 1.0), max(np.ptp(v), 1.0)
    fig_width = 9.0
    fig_height = float(np.clip(fig_width * span_v / span_h, 3.0, 8.0)) + 0.8

    with plt.rc_context(_STYLE):
        fig, ax = plt.subplots(figsize=(fig_width, fig_height))
        scatter = None
        for i, rig_id in enumerate(rig_ids):
            mask = np.array([hole.rig_id == rig_id for hole in holes])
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
                label=f"Rig {rig_id}",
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
        ax.set_title(f"{result.scenario.name}: {title}", pad=22)
        if scatter is not None:
            _colorbar(fig, ax, scatter, "Mean penetration rate before noise (m/min)")
        return _save(fig, path)


def select_hole_ids(result: SimulationResult, max_holes: int) -> list[str]:
    """Up to ``max_holes`` hole ids spread evenly over the pattern."""
    ids = [hole.hole_id for hole in result.holes]
    if max_holes <= 0 or not ids:
        return []
    if len(ids) <= max_holes:
        return ids
    picks = np.unique(np.linspace(0, len(ids) - 1, max_holes).round().astype(int))
    return [ids[i] for i in picks]


def write_plots(result: SimulationResult, plot_dir: str | Path) -> list[Path]:
    """Write the section, the plan view and a few hole logs; return the files written."""
    plot_dir = Path(plot_dir)
    written = [
        plot_section(result, plot_dir / "section.png"),
        plot_plan(result, plot_dir / "plan.png"),
    ]
    for hole_id in select_hole_ids(result, result.scenario.output.max_hole_logs):
        written.append(plot_hole_log(result, hole_id, plot_dir / f"hole_{hole_id}.png"))
    return written


__all__ = [
    "plot_hole_log",
    "plot_plan",
    "plot_section",
    "select_hole_ids",
    "write_plots",
]
