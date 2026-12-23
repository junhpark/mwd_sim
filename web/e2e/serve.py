"""The server of the browser tests: a fresh workspace with a few runs that the
simulator makes, served with the built UI (web/dist).

    python e2e/serve.py --port 8377

Runs (the run id is the name):
  bench_rotary_time      time-domain example, two 15 m holes with pipe changes
  drift_percussive_time  time-domain example, six top-hammer holes
  bench_rotary           quasi-static example, 96 holes
  imported               the imported example log (no truth data)
  imported_time          the imported example time log (no truth data, no scenario)

Scenarios kept in the workspace (they are presets of the scenario screen):
  small_time             bench_rotary_time with one 3 m hole, quick to run
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import uvicorn
import yaml

from mwd_sim.api.app import create_app
from mwd_sim.config import load_scenario
from mwd_sim.contract.importer import import_csv, load_mapping
from mwd_sim.contract.writer import write_run
from mwd_sim.engine import run_scenario
from mwd_sim.store import Workspace, dump_yaml

WEB = Path(__file__).resolve().parents[1]
REPO = WEB.parent
EXAMPLES = ("bench_rotary_time", "drift_percussive_time", "bench_rotary")


def build(root: Path) -> Workspace:
    shutil.rmtree(root, ignore_errors=True)
    ws = Workspace(root, scenario_dirs=[REPO / "scenarios"])
    for name in EXAMPLES:
        result = run_scenario(load_scenario(REPO / "scenarios" / f"{name}.yaml"))
        write_run(result, ws.runs_dir / name, plots=False)
        print(f"made {name}", flush=True)
    example = REPO / "examples" / "import"
    import_csv(
        example / "vendor_log.csv", load_mapping(example / "mapping.yaml"), ws.runs_dir / "imported"
    )
    import_csv(
        example / "vendor_time_log.csv",
        load_mapping(example / "mapping_time.yaml"),
        ws.runs_dir / "imported_time",
    )
    small = yaml.safe_load((REPO / "scenarios" / "bench_rotary_time.yaml").read_text("utf-8"))
    small["name"] = "small_time"
    small["pattern"] |= {"cols": 1, "hole_length_m": 3.0}
    ws.save_scenario("small_time", dump_yaml(small))
    return ws


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8377)
    parser.add_argument("--workspace", type=Path, default=WEB / "e2e" / ".workspace")
    args = parser.parse_args()
    ws = build(args.workspace)
    app = create_app(ws, WEB / "dist")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
