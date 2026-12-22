"""A temporary workspace with a few runs for the API tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mwd_sim.contract.importer import import_csv, load_mapping
from mwd_sim.contract.writer import write_run
from mwd_sim.store import Workspace

from .conftest import SCENARIO_DIR, example

IMPORT_DIR = Path(__file__).resolve().parents[1] / "examples" / "import"


def make_workspace(root: Path, names: tuple[str, ...] = ("drift_percussive_time",)) -> Workspace:
    """A workspace with the named examples as runs (run_id = name) and the imported
    example log as run ``imported``."""
    ws = Workspace(root, scenario_dirs=[SCENARIO_DIR])
    for name in names:
        write_run(example(name), ws.runs_dir / name, plots=False)
    import_csv(
        IMPORT_DIR / "vendor_log.csv",
        load_mapping(IMPORT_DIR / "mapping.yaml"),
        ws.runs_dir / "imported",
    )
    return ws


def detail(response: Any) -> dict[str, Any]:
    """The error of a response, which must have the one error shape."""
    data = response.json()
    assert set(data) == {"detail"}, data
    assert set(data["detail"]) == {"code", "message", "errors"}, data
    return data["detail"]
