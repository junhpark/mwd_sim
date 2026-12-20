"""Make the virtual site log of this example from a simulator run.

    mwd-sim run scenarios/v0/bench_rotary.yaml --out out/v0_bench_rotary --no-plots
    python examples/import/make_example.py out/v0_bench_rotary

The script takes the depth log of the first holes of the run and writes it with the
column names and field units of ``mapping.yaml``. No site data is involved.
"""

from __future__ import annotations

import sys
from pathlib import Path

from mwd_sim.contract.importer import load_mapping, write_source_csv
from mwd_sim.contract.reader import read_run

HERE = Path(__file__).resolve().parent
N_HOLES = 3


def main(run_dir: str) -> None:
    interval = read_run(run_dir).log["interval"]
    holes = list(dict.fromkeys(interval["hole_id"]))[:N_HOLES]
    selected = interval[interval["hole_id"].isin(holes)]
    path = write_source_csv(selected, load_mapping(HERE / "mapping.yaml"), HERE / "vendor_log.csv")
    print(f"wrote {path}: {len(selected)} rows, holes {', '.join(holes)}")


if __name__ == "__main__":
    main(sys.argv[1])
