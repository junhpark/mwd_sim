"""Tools: recommended operating regions and DTH air consumption (docs/EQUIPMENT.md §5)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from mwd_sim import units
from mwd_sim.data import load_table
from mwd_sim.equipment.profiles import M3_S_PER_M3_MIN, _number

# Tool kind required by each drilling method; None = no table for that method yet.
TOOL_KIND = {"ROTARY": "rotary_bit", "DTH": "dth_hammer", "TH": None}


def _range(low: str, high: str, scale: float) -> tuple[float, float] | None:
    a, b = _number(low), _number(high)
    return None if a is None or b is None else (a * scale, b * scale)


@dataclass(frozen=True)
class ToolSpec:
    """Recommended region of one tool. ``None`` = not published."""

    tool_id: str
    kind: str
    series: str
    variant: str
    size_range_m: tuple[float, float]
    wob_range_n: tuple[float, float] | None
    rot_speed_range_rad_s: tuple[float, float] | None
    source: str
    notes: str


@lru_cache(maxsize=1)
def load_tools() -> dict[str, ToolSpec]:
    tools: dict[str, ToolSpec] = {}
    for row in load_table("tools"):
        size = _range(row["size_min_mm"], row["size_max_mm"], units.M_PER_MM)
        assert size is not None, f"tools.csv: {row['tool_id']} has no size range"
        tools[row["tool_id"]] = ToolSpec(
            tool_id=row["tool_id"],
            kind=row["kind"],
            series=row["series"],
            variant=row["variant"],
            size_range_m=size,
            wob_range_n=_range(row["wob_min_kN"], row["wob_max_kN"], units.N_PER_KN),
            rot_speed_range_rad_s=_range(
                row["rpm_min"], row["rpm_max"], units.RAD_PER_REV / units.S_PER_MIN
            ),
            source=row["source"],
            notes=row["notes"],
        )
    return tools


def get_tool(tool_id: str) -> ToolSpec:
    tools = load_tools()
    if tool_id not in tools:
        raise ValueError(f"unknown tool '{tool_id}'; data/tools.csv lists {sorted(tools)}")
    return tools[tool_id]


@lru_cache(maxsize=1)
def _air_tables() -> dict[str, tuple[np.ndarray, np.ndarray]]:
    rows: dict[str, list[tuple[float, float]]] = {}
    for row in load_table("dth_air"):
        rows.setdefault(row["tool_id"], []).append(
            (float(row["pressure_bar"]), float(row["air_m3_min"]))
        )
    return {
        tool: (
            np.array([p for p, _ in sorted(points)]) * units.PA_PER_BAR,
            np.array([q for _, q in sorted(points)]) * M3_S_PER_M3_MIN,
        )
        for tool, points in rows.items()
    }


def air_table(tool_id: str) -> tuple[tuple[float, ...], tuple[float, ...]] | None:
    """Consumption table of a DTH hammer: inlet pressures (Pa, gauge) and flows (m³/s
    at the reference state of the source). None if the tool has no table."""
    tables = _air_tables()
    if tool_id not in tables:
        return None
    pressure, flow = tables[tool_id]
    return tuple(pressure.tolist()), tuple(flow.tolist())


def dth_air_consumption_m3_s(tool_id: str, pressure_pa: float) -> float | None:
    """Air consumption of a DTH hammer at a supply pressure, in m³/s.

    Interpolated linearly inside the published table only; ``None`` outside it. The
    pressure basis and the reference state of the flow are those of the source table
    (docs/EQUIPMENT.md §5).
    """
    tables = _air_tables()
    if tool_id not in tables:
        raise ValueError(f"no air consumption table for '{tool_id}'; known: {sorted(tables)}")
    pressure, flow = tables[tool_id]
    if not pressure[0] <= pressure_pa <= pressure[-1]:
        return None
    return float(np.interp(pressure_pa, pressure, flow))
