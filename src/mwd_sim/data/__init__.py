"""Reference tables shipped with the package.

The tables come from the design basis ("research kit v1"): the channel dictionary,
equipment profiles and motor options taken from manufacturer specification
sheets, a few tool operating ranges, the quality bits and the controller states. See
docs/DATA_CONTRACT.md and docs/EQUIPMENT.md for their meaning and sources.

The files are UTF-8 with a byte-order mark so that they open correctly in
spreadsheet programs; ``load_table`` strips it.
"""

from __future__ import annotations

import csv
from importlib import resources

TABLES = (
    "channels",
    "equipment",
    "motor_options",
    "profile_details",
    "tools",
    "dth_air",
    "quality_bits",
    "states",
)


def load_table(name: str) -> list[dict[str, str]]:
    """Return the rows of a reference table as dictionaries of strings.

    Empty cells are returned as empty strings: in these tables an empty cell means
    "not published / not confirmed", never zero.
    """
    if name not in TABLES:
        raise KeyError(f"unknown reference table {name!r}; expected one of {TABLES}")
    path = resources.files(__package__).joinpath(f"{name}.csv")
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))
