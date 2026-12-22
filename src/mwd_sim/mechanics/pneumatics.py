"""Air and water of the flushing circuit (docs/PHYSICS.md §5, eqs. D1 to D9).

Float functions without state. Pressures are gauge unless a name says ``abs``; flows
with ``ref`` in their name are volume flows at the reference state of the compressor
rating and of the hammer consumption table (taken as the same state, an assumption).

The hammer consumption table gives a flow for an inlet pressure only. Blow energy and
frequency are the assumed forms of eq. D8, not a property of any hammer.
"""

from __future__ import annotations

from collections.abc import Sequence
from math import pi

from mwd_sim import units

# Status of an operating point.
OK, SUPPLY_SHORT, OUT_OF_TABLE = "ok", "supply_short", "out_of_table"
STATUSES: tuple[str, ...] = (OK, SUPPLY_SHORT, OUT_OF_TABLE)

RHO_WATER_KG_M3 = 1000.0
_BISECT_STEPS = 60


def hammer_inlet_pa(p_receiver_pa: float, dp_line_pa: float, dp_pipe_pa: float = 0.0) -> float:
    """Eq. D1: pressure at the hammer inlet."""
    return p_receiver_pa - dp_line_pa - dp_pipe_pa


def back_pressure_pa(dp_annulus_pa: float, water_head_m: float) -> float:
    """Eq. D2 above the atmosphere: annulus loss and the head of water in the hole."""
    return dp_annulus_pa + RHO_WATER_KG_M3 * units.G_M_S2 * water_head_m


def hammer_dp_pa(p_inlet_pa: float, p_back_pa: float) -> float:
    """Eq. D3: pressure difference that drives the hammer; not below zero."""
    return max(0.0, p_inlet_pa - p_back_pa)


def annulus_area_m2(hole_d_m: float, pipe_od_m: float) -> float:
    """Eq. D5. A pipe that is not thinner than the hole leaves no annulus."""
    if pipe_od_m >= hole_d_m:
        raise ValueError(
            f"pipe outer diameter ({pipe_od_m * 1000:g} mm) must be smaller than the hole "
            f"diameter ({hole_d_m * 1000:g} mm)"
        )
    return pi * (hole_d_m**2 - pipe_od_m**2) / 4.0


def local_flow_m3_s(
    q_ref_m3_s: float,
    p_local_abs_pa: float,
    p_ref_abs_pa: float = float(units.ATM_PA),
    t_local_k: float = 1.0,
    t_ref_k: float = 1.0,
) -> float:
    """Eq. D6: volume flow of the same mass flow at a local pressure and temperature."""
    return q_ref_m3_s * (p_ref_abs_pa / p_local_abs_pa) * (t_local_k / t_ref_k)


def return_velocity_m_s(q_local_m3_s: float, annulus_area_m2: float) -> float:
    """Eq. D7."""
    return q_local_m3_s / annulus_area_m2


def table_flow_m3_s(
    pressure_pa: float, table_p_pa: Sequence[float], table_q: Sequence[float]
) -> float:
    """Hammer consumption at an inlet pressure: linear inside the table, held at its
    ends, zero below its lowest pressure (the hammer stops)."""
    if pressure_pa < table_p_pa[0]:
        return 0.0
    last = len(table_p_pa) - 1
    if pressure_pa >= table_p_pa[last]:
        return table_q[last]
    k = 0
    while pressure_pa > table_p_pa[k + 1]:
        k += 1
    share = (pressure_pa - table_p_pa[k]) / (table_p_pa[k + 1] - table_p_pa[k])
    return table_q[k] + share * (table_q[k + 1] - table_q[k])


def operating_point(
    p_set_pa: float,
    supply_ref_m3_s: float,
    table_p_pa: Sequence[float],
    table_q: Sequence[float],
    dp_line_pa: float = 0.0,
    leak_ref_m3_s: float = 0.0,
    bypass_ref_m3_s: float = 0.0,
) -> tuple[float, float, str]:
    """Operating point of a DTH hammer on a compressor (docs/PHYSICS.md §5).

    ``p_set_pa`` is the set supply pressure, ``supply_ref_m3_s`` what the compressor
    delivers. If the demand at the set pressure (hammer consumption, leak and bypass)
    is within the supply, the inlet pressure is the set pressure less the line loss.
    Otherwise the supply pressure falls to where demand and supply meet, found by
    bisection, and the point is marked ``supply_short``. An inlet pressure outside the
    consumption table is marked ``out_of_table`` (above it the top value is held;
    below it the hammer has stopped).

    Returns the inlet pressure, the hammer flow and the status.
    """
    other = leak_ref_m3_s + bypass_ref_m3_s
    low, high = table_p_pa[0], table_p_pa[len(table_p_pa) - 1]

    def demand(p_supply: float) -> float:
        return table_flow_m3_s(p_supply - dp_line_pa, table_p_pa, table_q) + other

    inlet = p_set_pa - dp_line_pa
    if demand(p_set_pa) <= supply_ref_m3_s:
        flow = table_flow_m3_s(inlet, table_p_pa, table_q)
        return inlet, flow, OK if low <= inlet <= high else OUT_OF_TABLE
    # Short of air: the pressure falls until the hammer takes what is left.
    bottom = low + dp_line_pa
    if demand(bottom) > supply_ref_m3_s or p_set_pa <= bottom:
        return min(inlet, low), 0.0, SUPPLY_SHORT  # not enough air to run the hammer
    a, b = bottom, p_set_pa
    for _ in range(_BISECT_STEPS):
        mid = 0.5 * (a + b)
        if demand(mid) > supply_ref_m3_s:
            b = mid
        else:
            a = mid
    inlet = a - dp_line_pa
    return inlet, table_flow_m3_s(inlet, table_p_pa, table_q), SUPPLY_SHORT


def hammer_performance(
    dp_pa: float, energy_rated_j: float, freq_rated_hz: float, dp_rated_pa: float
) -> tuple[float, float]:
    """Eq. D8: blow energy and frequency at a hammer pressure difference."""
    if dp_pa <= 0.0:
        return 0.0, 0.0
    ratio = dp_pa / dp_rated_pa
    return energy_rated_j * ratio, freq_rated_hz * ratio**0.5


def nozzle_loss_pa(k_noz_pa_s2_m6: float, q_ref_m3_s: float) -> float:
    """Eq. D9: pressure loss of the bit nozzles of a rotary bit, ``k_noz·Q_ref²``. The
    same form gives the pressure of the flushing water of a top hammer."""
    return k_noz_pa_s2_m6 * q_ref_m3_s * q_ref_m3_s
