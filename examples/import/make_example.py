"""Make the virtual site logs of this example from simulator runs.

    mwd-sim run scenarios/v0/bench_rotary.yaml --out out/v0_bench_rotary --no-plots
    python examples/import/make_example.py out/v0_bench_rotary

    mwd-sim run scenarios/bench_rotary_time.yaml --out out/bench_rotary_time --no-plots
    python examples/import/make_example.py out/bench_rotary_time

The script takes the depth log of the first holes of a run, or the start of the time
log of its first hole if the run has one, and writes it with the column names and
field units of ``mapping.yaml`` or ``mapping_time.yaml``. No site data is involved.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from mwd_sim.contract.importer import load_mapping, write_source_csv
from mwd_sim.contract.reader import read_run

HERE = Path(__file__).resolve().parent
N_HOLES = 3
TIME_LOG_DEPTH_M = 3.0  # the time log ends when the first hole is this deep
# The source of the time log has its own words for some of the states.
SOURCE_STATES = {"APPROACH": "Approach", "COLLAR": "Collaring", "DRILL": "Drilling"}


def time_log(sample: pd.DataFrame) -> None:
    first = sample[sample["hole_id"] == sample["hole_id"].iloc[0]]
    selected = first[first["bottom_m"] <= TIME_LOG_DEPTH_M].copy()
    selected["state"] = selected["state"].replace(SOURCE_STATES)
    path = write_source_csv(
        selected, load_mapping(HERE / "mapping_time.yaml"), HERE / "vendor_time_log.csv"
    )
    print(f"wrote {path}: {len(selected)} samples of hole {selected['hole_id'].iloc[0]}")


def main(run_dir: str) -> None:
    log = read_run(run_dir).log
    if "sample" in log:
        time_log(log["sample"])
        return
    interval = log["interval"]
    holes = list(dict.fromkeys(interval["hole_id"]))[:N_HOLES]
    selected = interval[interval["hole_id"].isin(holes)]
    path = write_source_csv(selected, load_mapping(HERE / "mapping.yaml"), HERE / "vendor_log.csv")
    print(f"wrote {path}: {len(selected)} rows, holes {', '.join(holes)}")


if __name__ == "__main__":
    main(sys.argv[1])
