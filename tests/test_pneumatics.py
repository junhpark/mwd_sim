"""Air and water of the flushing circuit (docs/PHASE3.md, work item 7; docs/PHYSICS.md
§5, eqs. D1 to D9)."""

from __future__ import annotations

import copy
from functools import cache
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from mwd_sim import units
from mwd_sim.config import Scenario
from mwd_sim.contract.check import check_log
from mwd_sim.engine import RunResult
from mwd_sim.equipment.rig_config import EquipmentError
from mwd_sim.equipment.tools import air_table
from mwd_sim.mechanics import pneumatics as pn

from .conftest import KIT_ROTARY, KIT_TOP_HAMMER
from .test_time_domain import KEY, KIT_DTH, run, samples, time_raw

PER_MIN = 1.0 / 60.0
BAR = 1.0e5


def table() -> tuple[tuple[float, ...], tuple[float, ...]]:
    found = air_table("ROK_600A")
    assert found is not None
    return found


def test_reference_values_d5_and_d7() -> None:
    """docs/PHYSICS.md §13: hole 165 mm, pipe 114 mm, return flow 0.30 m³/s."""
    area = pn.annulus_area_m2(0.165, 0.114)
    assert area == pytest.approx(0.01118, abs=5e-6)
    assert pn.return_velocity_m_s(0.30, area) == pytest.approx(26.84, abs=0.01)


@pytest.mark.parametrize("pipe_od_m", [0.165, 0.180])
def test_a_pipe_as_wide_as_the_hole_is_an_error(pipe_od_m: float) -> None:
    with pytest.raises(ValueError, match="must be smaller than the hole"):
        pn.annulus_area_m2(0.165, pipe_od_m)


def test_pressures_of_the_hammer() -> None:
    inlet = pn.hammer_inlet_pa(24 * BAR, 0.5 * BAR, 0.2 * BAR)  # eq. D1
    assert inlet == pytest.approx(23.3 * BAR)
    back = pn.back_pressure_pa(0.1 * BAR, 10.0)  # eq. D2 above the atmosphere
    assert back == pytest.approx(0.1 * BAR + 1000.0 * units.G_M_S2 * 10.0)
    assert pn.hammer_dp_pa(inlet, back) == pytest.approx(inlet - back)  # eq. D3
    assert pn.hammer_dp_pa(1.0e5, 2.0e5) == 0.0


def test_local_flow_keeps_the_mass_flow() -> None:
    """Eq. D6: the same mass at twice the absolute pressure takes half the volume."""
    atm = float(units.ATM_PA)
    assert pn.local_flow_m3_s(0.4, 2.0 * atm) == pytest.approx(0.2)
    assert pn.local_flow_m3_s(0.4, atm, atm, 330.0, 300.0) == pytest.approx(0.44)


def test_hammer_consumption_follows_the_published_table() -> None:
    table_p, table_q = table()
    assert table_p == pytest.approx((10.4 * BAR, 17.2 * BAR, 24.1 * BAR))
    for pressure, flow in zip(table_p, table_q, strict=True):
        assert pn.table_flow_m3_s(pressure, table_p, table_q) == pytest.approx(flow)
    assert table_q == pytest.approx((7.4 * PER_MIN, 16.7 * PER_MIN, 26.5 * PER_MIN))
    middle = pn.table_flow_m3_s(13.8 * BAR, table_p, table_q)
    assert middle == pytest.approx(0.5 * (7.4 + 16.7) * PER_MIN)
    assert pn.table_flow_m3_s(30 * BAR, table_p, table_q) == table_q[-1]  # held at the top
    assert pn.table_flow_m3_s(10 * BAR, table_p, table_q) == 0.0  # the hammer has stopped
    assert air_table("no_such_hammer") is None


def test_operating_point_with_enough_air() -> None:
    table_p, table_q = table()
    line, leak, bypass = 0.5 * BAR, 0.5 * PER_MIN, 1.0 * PER_MIN
    supply = 28.3 * PER_MIN
    inlet, flow, status = pn.operating_point(20 * BAR, supply, table_p, table_q, line, leak, bypass)
    assert status == pn.OK
    assert inlet == pytest.approx(19.5 * BAR)
    assert flow == pytest.approx(pn.table_flow_m3_s(inlet, table_p, table_q))
    assert flow + leak + bypass < supply


def test_operating_point_short_of_air() -> None:
    table_p, table_q = table()
    line, leak, bypass = 0.5 * BAR, 0.5 * PER_MIN, 1.0 * PER_MIN
    supply = 20.0 * PER_MIN
    inlet, flow, status = pn.operating_point(24 * BAR, supply, table_p, table_q, line, leak, bypass)
    assert status == pn.SUPPLY_SHORT
    assert inlet < 24 * BAR - line
    # Demand and supply meet at the operating point.
    assert flow + leak + bypass == pytest.approx(supply, rel=1e-9)
    assert flow == pytest.approx(pn.table_flow_m3_s(inlet, table_p, table_q), rel=1e-12)
    # More air, more pressure.
    higher, _, _ = pn.operating_point(24 * BAR, 22 * PER_MIN, table_p, table_q, line, leak, bypass)
    assert higher > inlet


def test_operating_point_outside_the_table() -> None:
    table_p, table_q = table()
    inlet, flow, status = pn.operating_point(30 * BAR, 40 * PER_MIN, table_p, table_q)
    assert (inlet, flow, status) == (30 * BAR, table_q[-1], pn.OUT_OF_TABLE)
    inlet, flow, status = pn.operating_point(8 * BAR, 40 * PER_MIN, table_p, table_q)
    assert (inlet, flow, status) == (8 * BAR, 0.0, pn.OUT_OF_TABLE)
    # Too little air even for the lowest pressure of the table: the hammer stops.
    inlet, flow, status = pn.operating_point(24 * BAR, 5 * PER_MIN, table_p, table_q)
    assert status == pn.SUPPLY_SHORT
    assert flow == 0.0
    assert inlet <= table_p[0]
    assert set(pn.STATUSES) == {"ok", "supply_short", "out_of_table"}


def test_hammer_performance_is_equation_d8() -> None:
    energy, freq = pn.hammer_performance(12 * BAR, 600.0, 30.0, 24 * BAR)
    assert energy == pytest.approx(300.0)
    assert freq == pytest.approx(30.0 * np.sqrt(0.5))
    assert pn.hammer_performance(0.0, 600.0, 30.0, 24 * BAR) == (0.0, 0.0)
    assert pn.nozzle_loss_pa(2.0e5, 0.5) == pytest.approx(0.5e5)  # eq. D9


# ------------------------------------------------------------------------ engine


def dth_raw(compressor_m3_per_min: float | None = None, **updates: Any) -> dict[str, Any]:
    entry = copy.deepcopy(KIT_DTH)
    entry["tool"] = {"id": "ROK_600A", "bit_d_mm": 165}
    if compressor_m3_per_min is not None:
        entry["assumed"] = {"air": {"compressor_flow_m3_per_min": compressor_m3_per_min}}
    return time_raw(entry, 0.5, **updates)


@cache
def enough_air() -> RunResult:
    """The DTH hole with a compressor that holds the set pressure (read by two tests)."""
    return run(dth_raw(30.0))


def test_a_small_compressor_cannot_hold_the_set_pressure() -> None:
    enough, short = enough_air(), run(dth_raw(20.0))
    table_p, table_q = table()
    inlet, flow, status = pn.operating_point(24 * BAR, 20.0 * PER_MIN, table_p, table_q)
    assert status == pn.SUPPLY_SHORT
    atm = float(units.ATM_PA)
    steady_ok = enough.interval[enough.interval["from_md_m"] >= 0.2]
    steady = short.interval[short.interval["from_md_m"] >= 0.2]
    assert steady_ok["air_p"].to_numpy() == pytest.approx(24 * BAR + atm, rel=1e-3)
    assert steady["air_p"].to_numpy() == pytest.approx(inlet + atm, rel=1e-3)
    assert steady["air_q_ref"].to_numpy() == pytest.approx(20.0 * PER_MIN, rel=1e-3)
    truth_ok = enough.interval_truth[enough.interval_truth["from_md_m"] >= 0.2]
    truth = short.interval_truth[short.interval_truth["from_md_m"] >= 0.2]
    assert truth_ok["dp_hammer_Pa"].to_numpy() == pytest.approx(24 * BAR, rel=1e-6)
    assert truth["dp_hammer_Pa"].to_numpy() == pytest.approx(inlet, rel=1e-6)
    assert truth["rop_true_m_s"].mean() < truth_ok["rop_true_m_s"].mean()
    # The truth side names the cause; with enough air there is no such event.
    events = short.truth["event_truth"]
    found = events[events["type"] == "supply_drop"]
    assert list(found["cause"]) == ["demand"]
    assert found["md_end_m"].iloc[0] == pytest.approx(0.5, abs=0.01)
    assert "supply_drop" not in set(enough.truth["event_truth"]["type"])
    for result in (enough, short):
        assert [f for f in check_log(result.log).findings if f.severity == "error"] == []


def test_return_velocity_is_written_to_the_truth_side() -> None:
    result = enough_air()
    truth = result.interval_truth[result.interval_truth["from_md_m"] >= 0.2]
    rig = result.rig_configs[0]
    table_p, table_q = table()
    flow = pn.table_flow_m3_s(24 * BAR, table_p, table_q)
    expected = flow / pn.annulus_area_m2(0.165, rig.actual.string.pipe_od_m)
    assert truth["u_return_m_s"].to_numpy() == pytest.approx(expected, rel=1e-9)
    assert "dp_hammer_Pa" in result.truth["sample_truth"].columns


def test_a_hammer_without_a_table_uses_the_assumed_flow() -> None:
    result = run(time_raw(KIT_DTH, 0.5))
    steady = result.interval[result.interval["from_md_m"] >= 0.3]
    dyn = result.rig_configs[0].actual_dyn
    assert dyn is not None
    assert result.rig_configs[0].air_table is None
    assert steady["air_q_ref"].to_numpy() == pytest.approx(dyn.air_hammer_flow_m3_s, rel=1e-3)
    assert "supply_drop" not in set(result.truth["event_truth"]["type"])


def test_rotary_flushing_air_and_top_hammer_water() -> None:
    atm = float(units.ATM_PA)
    rotary = run(time_raw(KIT_ROTARY, 0.5))
    dyn = rotary.rig_configs[0].actual_dyn
    assert dyn is not None
    steady = rotary.interval[rotary.interval["from_md_m"] >= 0.2]
    assert steady["air_q_ref"].to_numpy() == pytest.approx(dyn.air_compressor_flow_m3_s, rel=1e-3)
    # Eq. D9: all of the nozzle loss at the compressor flow.
    assert steady["air_p"].to_numpy() == pytest.approx(atm + dyn.air_nozzle_loss_pa, abs=1000.0)
    assert "dp_hammer_Pa" not in rotary.interval_truth.columns
    assert (rotary.interval_truth["u_return_m_s"].iloc[4:] > 0).all()

    water = run(time_raw(KIT_TOP_HAMMER, 0.5))
    dyn = water.rig_configs[0].actual_dyn
    assert dyn is not None
    steady = water.interval[water.interval["from_md_m"] >= 0.2]
    assert steady["water_q"].to_numpy() == pytest.approx(dyn.water_flow_m3_s, rel=1e-3)
    assert steady["water_p"].to_numpy() == pytest.approx(dyn.water_pressure_pa, rel=1e-3)
    area = pn.annulus_area_m2(
        water.rig_configs[0].bit_d_m, water.rig_configs[0].actual.string.pipe_od_m
    )
    truth = water.interval_truth[water.interval_truth["from_md_m"] >= 0.2]
    assert truth["u_return_m_s"].to_numpy() == pytest.approx(dyn.water_flow_m3_s / area)


def test_flushing_stops_while_a_rod_is_added() -> None:
    entry = copy.deepcopy(KIT_TOP_HAMMER)
    entry["string"] = {**entry.get("string", {}), "rod_length_m": 0.5}
    raw = time_raw(entry, 1.0)
    raw["effects"]["rod_change"] = {"enabled": True, "time_s": 5.0}
    result = run(raw)
    table_ = samples(result)
    paused = table_[table_["state"] == "ROD_CHANGE"].iloc[5:-5]
    assert len(paused) > 20
    assert (paused["water_q"] == 0.0).all()
    assert (paused["water_p"] == 0.0).all()
    drilling = table_[table_["state"] == "DRILL"]
    assert (drilling["water_q"].iloc[20:] > 0.0).all()


def test_water_in_the_hole_does_not_show_in_the_supply_pressure() -> None:
    raw = dth_raw(30.0)
    raw["effects"]["injections"] = [
        {"type": "water_head", "from_md_m": 0.3, "to_md_m": 0.5, "head_m": 20.0}
    ]
    result = run(raw)
    both = result.interval.merge(result.interval_truth, on=KEY, validate="one_to_one")
    dry, wet = both[both["from_md_m"].between(0.15, 0.2)], both[both["from_md_m"] >= 0.35]
    head_pa = 1000.0 * units.G_M_S2 * 20.0
    assert wet["dp_hammer_Pa"].to_numpy() == pytest.approx(24 * BAR - head_pa, rel=1e-6)
    assert wet["air_p"].to_numpy() == pytest.approx(dry["air_p"].iloc[0])
    assert wet["rop_true_m_s"].max() < dry["rop_true_m_s"].min()
    events = result.truth["event_truth"]
    rise = events[events["type"] == "backpressure_rise"]
    assert list(rise["cause"]) == ["water_head"]
    assert rise["magnitude"].iloc[0] == pytest.approx(head_pa)
    assert (rise["md_start_m"].iloc[0], rise["md_end_m"].iloc[0]) == pytest.approx((0.3, 0.5))


def test_the_annulus_is_checked_when_the_configuration_is_resolved() -> None:
    entry = copy.deepcopy(KIT_DTH)
    entry["string"] = {"pipe_od_mm": 120}
    with pytest.raises((EquipmentError, ValidationError, ValueError), match="pipe_od_mm"):
        run(time_raw(entry, 0.5))


def test_flushing_injections_need_the_time_domain_engine() -> None:
    raw = dth_raw()
    raw["engine"]["kind"] = "quasi_static"
    raw["equipment"][0].pop("logger")
    raw["effects"]["injections"] = [
        {"type": "supply_drop", "from_md_m": 0.5, "to_md_m": 1.0, "factor": 0.8}
    ]
    with pytest.raises(ValidationError, match=r"effects\.injections\[0\]"):
        Scenario.model_validate(raw)
    with pytest.raises(ValidationError, match="factor"):
        bad = dth_raw()
        bad["effects"]["injections"] = [
            {"type": "supply_drop", "from_md_m": 0.5, "to_md_m": 1.0, "factor": 1.5}
        ]
        Scenario.model_validate(bad)
