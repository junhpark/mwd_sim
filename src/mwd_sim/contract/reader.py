"""Read a run directory written in the form of the data contract."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from mwd_sim import units
from mwd_sim.contract import tables
from mwd_sim.geology.grid import RockGrid

_BOOL = {"True": True, "False": False, "true": True, "false": False, "1": True, "0": False}


@dataclass(frozen=True)
class RunData:
    """Tables of a run directory. ``truth`` and ``grid`` are empty for imported logs."""

    root: Path
    name: str
    log: dict[str, pd.DataFrame]
    truth: dict[str, pd.DataFrame] = field(default_factory=dict)
    grid: RockGrid | None = None
    manifest: dict[str, Any] = field(default_factory=dict)
    rig_documents: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Rows of every file below prediction/ (docs/DATA_CONTRACT.md §3.9), or None.
    prediction: pd.DataFrame | None = None

    @property
    def kind(self) -> str:
        """``simulated``, ``manual`` or ``imported``. Runs written before the manifest
        held it are imported if they have no truth data."""
        default = "simulated" if self.truth or self.grid is not None else "imported"
        return str(self.manifest.get("kind", default))


def read_table(name: str, path: str | Path) -> pd.DataFrame:
    """Read one table of the contract with the column types of its schema.

    Columns that the schema does not know are kept as read, so that the checker can
    report them.
    """
    schema = tables.SCHEMAS[name]
    header = pd.read_csv(path, nrows=0, encoding="utf-8").columns
    dtypes: dict[str, Any] = {}
    for col_name in header:
        column = schema.column(col_name)
        if column is None:
            continue
        dtypes[col_name] = {"str": str, "bool": str, "int": "Int64", "float": float}[column.dtype]
    frame = pd.read_csv(path, dtype=dtypes, encoding="utf-8", keep_default_na=True)
    for col_name in header:
        column = schema.column(col_name)
        if column is None:
            continue
        if column.dtype == "bool":
            flags = frame[col_name].map(_BOOL)
            # A blank stays blank where the column allows it.
            frame[col_name] = flags.astype("boolean" if flags.isna().any() else bool)
        elif column.dtype == "str":
            frame[col_name] = frame[col_name].astype(object).where(frame[col_name].notna(), None)
    return frame


def read_geology(path: str | Path) -> RockGrid:
    """Rock grid from ``truth/geology.npz``."""
    with np.load(path) as data:
        return RockGrid(
            origin_m=tuple(float(v) for v in data["origin_m"]),
            cell_m=tuple(float(v) for v in data["cell_m"]),
            unit_names=tuple(str(v) for v in data["unit_names"]),
            unit_id=data["unit_id"],
            ucs_pa=units.mpa_to_pa(data["ucs_MPa"].astype(float)),
            abrasivity=data["abrasivity"].astype(float),
            fracture_index=data["fracture_index"].astype(float),
            is_void=data["is_void"],
        )


def read_run(root: str | Path) -> RunData:
    """Read every table found below a run directory (``log/`` and, if present, ``truth/``).

    ``root`` may also be the ``log/`` directory itself.
    """
    root = Path(root)
    if root.name == "log" and not (root / "log").is_dir():
        root = root.parent
    if not (root / "log").is_dir():
        raise FileNotFoundError(f"{root}: no log/ directory")
    log: dict[str, pd.DataFrame] = {}
    truth: dict[str, pd.DataFrame] = {}
    for name, schema in tables.SCHEMAS.items():
        path = root / schema.file
        if schema.side != "prediction" and path.is_file():
            (log if schema.side == "log" else truth)[name] = read_table(name, path)
    predictions = [
        read_table("prediction", path)
        for path in sorted((root / tables.PREDICTION_DIR).glob("*.csv"))
    ]
    manifest_path = root / "manifest.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    )
    documents = {
        path.stem: yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted((root / "log" / "rig_config").glob("*.yaml"))
    }
    geology = root / "truth" / "geology.npz"
    return RunData(
        root=root,
        name=str(manifest.get("scenario", root.name)),
        log=log,
        truth=truth,
        grid=read_geology(geology) if geology.is_file() else None,
        manifest=manifest,
        rig_documents=documents,
        prediction=pd.concat(predictions, ignore_index=True) if predictions else None,
    )
