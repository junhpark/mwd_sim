"""The gauges of the console (docs/PHASE5.md, design 5)."""

from __future__ import annotations

from typing import Any

import pytest

from mwd_sim import units
from mwd_sim.config import load_scenario
from mwd_sim.equipment.rig_config import RigConfig, setting_window
from mwd_sim.report import console

from .conftest import SCENARIO_DIR

TIME_SCENARIOS = (
    "bench_rotary_time",
    "drift_percussive_time",
    "bench_dth_time",
    "fan_longhole_time",
)
ALL = ("rop_m_s", "p_feed_A", "p_rot_in", "rpm", "p_perc", "air_p")


def rig_of(name: str) -> RigConfig:
    return load_scenario(SCENARIO_DIR / f"{name}.yaml").rig_configs()[0]


def by_channel(rig: RigConfig) -> dict[str, dict[str, Any]]:
    return {gauge["channel"]: gauge for gauge in console.gauges(rig, ALL)}


def band(gauge: dict[str, Any], kind: str) -> dict[str, Any] | None:
    return next((b for b in gauge["bands"] if b["kind"] == kind), None)


@pytest.mark.parametrize("name", TIME_SCENARIOS)
def test_the_gauges_of_a_method_in_the_order_of_the_console(name: str) -> None:
    rig = rig_of(name)
    last = "p_perc" if rig.method == "TH" else "air_p"
    gauges = console.gauges(rig, ALL)
    assert [g["channel"] for g in gauges] == ["rop_m_s", "p_feed_A", "p_rot_in", "rpm", last]
    assert {g["channel"]: g["kind"] for g in gauges}["rop_m_s"] == "derived"
    assert all(g["kind"] == "measured" for g in gauges if g["channel"] != "rop_m_s")
    for gauge in gauges:
        assert gauge["min"] == 0.0 < gauge["max"]
        # The bands lie end to end from the start of the scale to its end.
        bands = gauge["bands"]
        if bands:
            assert bands[0]["low"] == 0.0 and bands[-1]["high"] == gauge["max"]
            assert all(a["high"] == b["low"] for a, b in zip(bands, bands[1:], strict=False))
            assert [b["kind"] for b in bands if b["kind"] != "low"][0] == "normal"


@pytest.mark.parametrize("name", TIME_SCENARIOS)
def test_the_bands_are_the_operating_limits(name: str) -> None:
    """The normal band of a setting is its ``setting_window``, in the display unit."""
    rig = rig_of(name)
    window = setting_window(rig)
    gauges = by_channel(rig)
    to_bar = 1.0 / float(units.bar_to_pa(1.0))
    to_rpm = float(units.rad_s_to_rpm(1.0))
    cases = [
        ("p_feed_A", "feed_pressure_pa", to_bar, "feed_pressure_bar"),
        ("rpm", "omega_rad_s", to_rpm, "rpm"),
    ]
    if rig.method == "TH":
        cases.append(("p_perc", "percussion_pressure_pa", to_bar, "percussion_pressure_bar"))
    for channel, key, scale, setting in cases:
        low, high = window[key]
        gauge = gauges[channel]
        normal = band(gauge, "normal")
        assert normal is not None
        assert gauge["setting"] == setting
        assert normal["low"] == pytest.approx(low * scale, rel=1e-5)
        assert normal["high"] == pytest.approx(high * scale, rel=1e-5)
        assert gauge["max"] > normal["high"]  # room for the limit band
        limit = band(gauge, "limit")
        assert limit is not None and limit["low"] == normal["high"]
        assert (band(gauge, "low") is not None) == (low > 0)


def test_the_air_gauge_reads_absolute_pressure() -> None:
    """The air pressure is logged as an absolute pressure; the limits are gauge pressures."""
    dth = rig_of("bench_dth_time")
    gauge = by_channel(dth)["air_p"]
    low, high = setting_window(dth)["percussion_pressure_pa"]
    normal = band(gauge, "normal")
    assert gauge["unit"] == "bar abs"
    assert gauge["setting"] == "percussion_pressure_bar"  # the air drives the hammer
    assert normal is not None
    assert normal["high"] == pytest.approx((high + units.ATM_PA) / 1e5, rel=1e-5)
    rotary = rig_of("bench_rotary_time")
    gauge = by_channel(rotary)["air_p"]
    normal = band(gauge, "normal")
    assert rotary.profile is not None and rotary.profile.air_pressure_pa is not None
    assert gauge["setting"] is None
    assert normal is not None
    assert normal["high"] == pytest.approx(
        (rotary.profile.air_pressure_pa + units.ATM_PA) / 1e5, rel=1e-5
    )


def test_the_rotation_pressure_limit_is_the_torque_limit() -> None:
    """Eq. H1 inverted: the inlet pressure at which the nominal drive gives the limit."""
    rig = rig_of("bench_rotary_time")
    limit = console.rotation_pressure_limit_pa(rig)
    assert limit is not None and rig.limits.torque_max_nm is not None
    drive = rig.nominal.rotation
    torque = (limit - drive.return_pressure_pa) * drive.torque_per_pa
    assert torque == pytest.approx(rig.limits.torque_max_nm.value)
    normal = band(by_channel(rig)["p_rot_in"], "normal")
    assert normal is not None and normal["high"] == pytest.approx(limit / 1e5, rel=1e-5)


def test_a_limit_beyond_the_sensor_leaves_the_scale_to_the_sensor() -> None:
    rig = rig_of("fan_longhole_time")
    limit = console.rotation_pressure_limit_pa(rig)
    top = rig.sensors["p_rot_in"].range[1]
    assert limit is not None and limit > top
    gauge = by_channel(rig)["p_rot_in"]
    assert gauge["max"] == pytest.approx(top / 1e5)
    assert gauge["bands"] == []


def test_the_rate_gauge_has_a_scale_and_no_bands() -> None:
    for name in TIME_SCENARIOS:
        gauge = by_channel(rig_of(name))["rop_m_s"]
        assert gauge["unit"] == "m/min"
        assert gauge["bands"] == [] and gauge["setting"] is None
        assert 1.0 <= gauge["max"] <= 5.0


def test_a_channel_that_is_not_logged_has_no_gauge() -> None:
    rig = rig_of("drift_percussive_time")
    gauges = console.gauges(rig, ["p_feed_A", "rpm"])
    assert [g["channel"] for g in gauges] == ["p_feed_A", "rpm"]
    assert console.console(None, ALL)["gauges"] == []
    made = console.console(rig, ALL)
    assert made["warning_states"] == ["LIMIT", "ANTI_JAM", "FAULT"]
    assert set(made["warning_events"]) >= {"depth_jump", "value_frozen"}


def test_a_log_without_a_configuration_has_gauges_on_its_own_scales() -> None:
    """A log that was brought in: no limits to take, so no bands; every scale ends on
    a round number above the high values of the log."""
    gauges = console.log_gauges(
        {"rop_m_s": 0.02, "p_feed_A": 152e5, "rpm": 0.0, "p_rot_in": float("nan"), "air_p": 4.1e5}
    )
    assert [g["channel"] for g in gauges] == ["rop_m_s", "p_feed_A", "air_p"]
    assert all(g["bands"] == [] and g["setting"] is None and g["min"] == 0.0 for g in gauges)
    rate, feed, air = gauges
    assert (rate["unit"], rate["kind"], rate["max"]) == ("m/min", "derived", 1.5)  # 1.2 m/min
    assert (feed["unit"], feed["kind"], feed["max"]) == ("bar", "measured", 200.0)  # 152 bar
    assert air["max"] == 5.0  # 4.1 bar abs
    assert console.log_gauges({}) == []


@pytest.mark.parametrize(
    ("value", "rounded"),
    [
        (0.9, 1.0),
        (1.0, 1.0),
        (1.2, 1.5),
        (184.9, 200.0),
        (223.7, 250.0),
        (9.9, 10.0),
        (0.031, 0.04),
    ],
)
def test_scales_end_on_round_numbers(value: float, rounded: float) -> None:
    assert console.round_up(value) == pytest.approx(rounded)
