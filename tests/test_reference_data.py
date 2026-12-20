"""Reference tables from the design basis (src/mwd_sim/data, docs/DATA_CONTRACT.md)."""

from __future__ import annotations

import pytest

from mwd_sim.data import TABLES, load_table


@pytest.mark.parametrize("name", TABLES)
def test_tables_load_and_have_rows(name: str) -> None:
    rows = load_table(name)
    assert rows
    assert all(None not in row for row in rows)  # no row longer than the header
    assert not any(key.startswith("\ufeff") for key in rows[0])  # byte-order mark stripped


def test_unknown_table_is_rejected() -> None:
    with pytest.raises(KeyError):
        load_table("no_such_table")


def test_channel_dictionary() -> None:
    rows = load_table("channels")
    fields = [row["field"] for row in rows]
    assert len(fields) == len(set(fields)) == 37
    assert {row["origin"] for row in rows} <= {
        "key",
        "sensor",
        "logger",
        "derived",
        "survey",
        "event",
        "tool",
        "controller",
        "command",
    }
    by_field = {row["field"]: row for row in rows}
    # Pressures state whether they are gauge or absolute (docs/PHYSICS.md §1).
    assert by_field["p_perc"]["unit_or_type"] == "Pa_g"
    assert by_field["air_p"]["unit_or_type"] == "Pa_abs"
    # Measured pressures and the quantities derived from them are different channels.
    assert by_field["p_feed_A"]["origin"] == "sensor"
    assert by_field["wob_N"]["origin"] == "derived"


def test_equipment_profiles() -> None:
    rows = load_table("equipment")
    keys = [(row["profile"], row["method"]) for row in rows]
    assert len(keys) == len(set(keys)) == 7
    assert {row["method"] for row in rows} == {"TH", "DTH", "ROTARY"}
    by_key = {key: row for key, row in zip(keys, rows, strict=True)}

    jumbo = by_key[("DD422i_RD525_OMS125", "TH")]
    assert (jumbo["impact_kW"], jumbo["impact_Hz"], jumbo["impact_max_bar"]) == ("25", "93", "220")
    assert (jumbo["rpm_max"], jumbo["torque_Nm"], jumbo["feed_or_pulldown_kN"]) == (
        "280",
        "625",
        "25",
    )

    # One rig, two drilling methods: stored as separate configurations.
    rotary = by_key[("DR410i_MRH10", "ROTARY")]
    dth = by_key[("DR410i_MRH10", "DTH")]
    assert (rotary["air_m3_min"], rotary["air_bar"]) == ("45.3", "6.9")
    assert (dth["air_m3_min"], dth["air_bar"]) == ("41", "24.1")
    # Not published on the specification sheet: empty, not zero.
    assert rotary["torque_Nm"] == ""
    assert all(row["source"] for row in rows)


def test_motor_options_are_bundles() -> None:
    motors = {row["motor"]: row for row in load_table("motor_options")}
    assert set(motors) == {"OMS80", "OMS125", "OMS160"}
    pairs = {name: (int(row["torque_Nm"]), int(row["rpm_max"])) for name, row in motors.items()}
    assert pairs == {"OMS80": (400, 400), "OMS125": (625, 280), "OMS160": (700, 225)}
    # No single motor offers both the highest torque and the highest speed.
    assert (700, 400) not in pairs.values()
    # The rig profile uses the OMS125 bundle.
    jumbo = next(r for r in load_table("equipment") if r["profile"] == "DD422i_RD525_OMS125")
    assert (int(jumbo["torque_Nm"]), int(jumbo["rpm_max"])) == pairs["OMS125"]


def test_tool_ranges_and_dth_air() -> None:
    tools = {row["tool_id"]: row for row in load_table("tools")}
    x30 = tools["RR_200-229_X30S30"]
    assert float(x30["wob_min_kN"]) == pytest.approx(16 * 4.448222, abs=0.05)
    assert float(x30["wob_max_kN"]) == pytest.approx(35 * 4.448222, abs=0.05)
    assert (x30["rpm_min"], x30["rpm_max"]) == ("75", "120")
    # Changing the bit column changes load and speed ranges together.
    x60 = tools["RR_200-229_X60S60"]
    assert (x60["wob_min_klbf"], x60["wob_max_klbf"]) == ("25", "55")
    assert (x60["rpm_min"], x60["rpm_max"]) == ("60", "100")

    air = load_table("dth_air")
    assert {row["tool_id"] for row in air} <= tools.keys()
    for hammer in ("ROK_600A", "ROK_600T"):
        points = [
            (float(r["pressure_bar"]), float(r["air_m3_min"]))
            for r in air
            if r["tool_id"] == hammer
        ]
        assert len(points) == 3
        assert points == sorted(points)  # consumption rises with pressure


def test_quality_bits_and_states() -> None:
    bits = [int(row["bit"]) for row in load_table("quality_bits")]
    assert bits == [2**i for i in range(12)]
    assert {row["set_by"] for row in load_table("quality_bits")} == {"logger", "consumer"}

    states = load_table("states")
    names = [row["state"] for row in states]
    assert len(names) == len(set(names)) == 13
    assert {row["new_depth"] for row in states} == {"yes", "no"}
    new_depth = {row["state"] for row in states if row["new_depth"] == "yes"}
    assert new_depth == {"COLLAR", "DRILL", "LIMIT", "REAM"}
