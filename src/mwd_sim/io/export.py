"""Write the output files of a run (docs/v0/ARCHITECTURE.md §6)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from mwd_sim import __version__, units
from mwd_sim.conventions import dip_from_theta
from mwd_sim.drilling.simulate import SimulationResult

FLOAT_FORMAT = "%.6g"  # six significant digits
HOLE_COLUMNS = (
    "hole_id",
    "rig_id",
    "operator_id",
    "order",
    "row",
    "col",
    "x_m",
    "y_m",
    "z_m",
    "dip_deg",
    "azimuth_deg",
    "dir_x",
    "dir_y",
    "dir_z",
    "length_m",
)


def holes_table(result: SimulationResult) -> pd.DataFrame:
    """Hole list: collar coordinates, direction, length, rig and drilling order."""
    operator = {entry.config_id: entry.operator_id for entry in result.scenario.equipment}
    rows = [
        (
            hole.hole_id,
            hole.config_id,
            operator[hole.config_id],
            hole.order,
            hole.row,
            hole.col,
            *hole.collar_m,
            dip_from_theta(hole.theta_deg),
            hole.az_deg,
            *hole.direction,
            hole.length_m,
        )
        for hole in result.holes
    ]
    return pd.DataFrame(rows, columns=list(HOLE_COLUMNS))


def _write_csv(frame: pd.DataFrame, path: Path) -> None:
    frame.to_csv(path, index=False, float_format=FLOAT_FORMAT, lineterminator="\n")


def write_outputs(
    result: SimulationResult, out_dir: str | Path, plots: bool | None = None
) -> dict[str, Path]:
    """Write every output file into ``out_dir`` and return the paths by name.

    ``plots`` overrides ``output.plots`` of the scenario when given.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cfg, grid = result.scenario, result.grid
    paths = {
        "mwd": out / "mwd.csv",
        "truth": out / "truth.csv",
        "holes": out / "holes.csv",
        "geology": out / "geology.npz",
        "scenario": out / "scenario.yaml",
        "manifest": out / "manifest.json",
    }
    holes = holes_table(result)
    _write_csv(result.mwd, paths["mwd"])
    _write_csv(result.truth, paths["truth"])
    _write_csv(holes, paths["holes"])
    np.savez_compressed(
        paths["geology"],
        unit_id=grid.unit_id,
        ucs_mpa=units.pa_to_mpa(grid.ucs_pa).astype(np.float32),
        abrasivity=grid.abrasivity.astype(np.float32),
        fracture_index=grid.fracture_index.astype(np.float32),
        is_void=grid.is_void,
        origin_m=np.asarray(grid.origin_m),
        cell_m=np.asarray(grid.cell_m),
        unit_names=np.asarray(grid.unit_names),
    )
    paths["scenario"].write_text(
        yaml.safe_dump(cfg.to_dict(), sort_keys=False, allow_unicode=True), encoding="utf-8"
    )

    plot_paths: list[Path] = []
    if cfg.output.plots if plots is None else plots:
        from mwd_sim.io.plots import write_plots

        plot_paths = write_plots(result, out / "plots")
        paths["plots"] = out / "plots"

    manifest = {
        "package": "mwd-sim",
        "version": __version__,
        "scenario": cfg.name,
        "seed": cfg.seed,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rows": {"mwd": len(result.mwd), "truth": len(result.truth), "holes": len(holes)},
        "grid_shape": list(grid.shape),
        "files": sorted(
            [p.name for name, p in paths.items() if name not in ("manifest", "plots")]
            + ["manifest.json"]
            + [f"plots/{p.name}" for p in plot_paths]
        ),
    }
    paths["manifest"].write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return paths
