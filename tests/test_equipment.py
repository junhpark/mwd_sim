"""Equipment profiles, tools and limit regions (docs/EQUIPMENT.md, docs/PHASE2.md T2)."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from mwd_sim import units
from mwd_sim.cli import app
from mwd_sim.config import EquipmentEntry, Scenario
from mwd_sim.equipment.profiles import get_profile, load_profiles, motor_options_for
from mwd_sim.equipment.rig_config import (
    EquipmentError,
    assumed_defaults,
    nominal_feed_force_n,
    resolve_rig_config,
)
from mwd_sim.equipment.tools import dth_air_consumption_m3_s, get_tool, load_tools

from .conftest import deep_update, kit_raw

ROTARY: dict[str, Any] = {
    "config_id": "R1-A",
    "profile": "DR410i_MRH10",
    "method": "ROTARY",
    "tool": {"id": "RR_200-229_X30S30", "bit_d_mm": 229},
    "control": {"feed_force_kn": 140, "rpm": 90},
    "limits": {"torque_max_nm": 12000},
}
JUMBO: dict[str, Any] = {
    "config_id": "J1-A",
    "profile": "DD422i_RD525_OMS125",
    "method": "TH",
    "tool": {"bit_d_mm": 45},
    "control": {"percussion_pressure_bar": 180, "feed_pressure_bar": 60, "rpm": 180},
}


def resolve(base: dict[str, Any], model: str = "kit_v1", **updates: Any):
    data = deep_update(copy.deepcopy(base), copy.deepcopy(updates))
    return resolve_rig_config(EquipmentEntry.model_validate(data), model)  # type: ignore[arg-type]


# -------------------------------------------------------------------------- profiles


def test_profiles_are_keyed_by_profile_and_method() -> None:
    profiles = load_profiles()
    assert len(profiles) == 7
    rotary = get_profile("DR410i_MRH10", "ROTARY")
    dth = get_profile("DR410i_MRH10", "DTH")
    assert rotary.hole_d_range_m == pytest.approx((0.152, 0.251))
    assert rotary.feed_force_max_n == pytest.approx(222e3)
    assert rotary.rot_speed_max_rad_s == pytest.approx(units.rpm_to_rad_s(160))
    assert rotary.torque_max_nm is None  # not published: None, not zero
    assert rotary.impact_power_w is None
    assert rotary.air_pressure_pa == pytest.approx(6.9e5)
    assert dth.air_pressure_pa == pytest.approx(24.1e5)
    assert dth.air_flow_m3_s == pytest.approx(41 / 60)
    assert rotary.source == "A06_p2"


def test_profile_details_and_rated_point() -> None:
    rotary = get_profile("DR410i_MRH10", "ROTARY")
    assert rotary.rot_power_max_w == pytest.approx(112e3)
    assert rotary.detail("bit_load_rating").value == 26308
    jumbo = get_profile("DD422i_RD525_OMS125", "TH")
    assert jumbo.impact_energy_rated_j == pytest.approx(268.82, abs=0.01)  # eq. W1
    assert jumbo.rot_power_max_w is None
    assert get_profile("DP1500i_S5", "TH").impact_pressure_min_pa == pytest.approx(90e5)
    assert get_profile("DP1500i_S5", "TH").impact_energy_rated_j is None  # no frequency published


def test_unknown_profile_or_method_is_reported() -> None:
    with pytest.raises(ValueError, match="unknown profile 'DX999'"):
        get_profile("DX999", "TH")
    with pytest.raises(ValueError, match=r"no method 'ROTARY'.*\['TH'\]"):
        get_profile("DD422i_RD525_OMS125", "ROTARY")


def test_motor_options_belong_to_the_rock_drill() -> None:
    bundles = motor_options_for("DD422i_RD525_OMS125")
    assert set(bundles) == {"OMS80", "OMS125", "OMS160"}
    assert bundles["OMS160"].torque_max_nm == 700
    assert bundles["OMS160"].rot_speed_max_rad_s == pytest.approx(units.rpm_to_rad_s(225))
    assert motor_options_for("DR410i_MRH10") == {}


# ----------------------------------------------------------------------------- tools


def test_tool_regions() -> None:
    tools = load_tools()
    bit = get_tool("RR_200-229_X30S30")
    assert bit.size_range_m == pytest.approx((0.200, 0.229))
    assert bit.wob_range_n == pytest.approx((71.2e3, 155.7e3))
    assert bit.rot_speed_range_rad_s == pytest.approx(
        (units.rpm_to_rad_s(75), units.rpm_to_rad_s(120))
    )
    assert tools["ROK_600A"].wob_range_n is None
    with pytest.raises(ValueError, match="unknown tool"):
        get_tool("RR_999")


def test_dth_air_consumption_is_interpolated_inside_the_table_only() -> None:
    assert dth_air_consumption_m3_s("ROK_600A", 17.2e5) == pytest.approx(16.7 / 60)
    assert dth_air_consumption_m3_s("ROK_600A", 13.8e5) == pytest.approx(12.05 / 60)
    assert dth_air_consumption_m3_s("ROK_600T", 24.1e5) == pytest.approx(32.4 / 60)
    assert dth_air_consumption_m3_s("ROK_600A", 10.0e5) is None  # below the table
    assert dth_air_consumption_m3_s("ROK_600A", 30.0e5) is None  # above the table
    with pytest.raises(ValueError, match="no air consumption table"):
        dth_air_consumption_m3_s("RR_200-229_X30S30", 17.2e5)


# --------------------------------------------------------------------- limit regions


def test_valid_rotary_configuration_and_its_region() -> None:
    rig = resolve(ROTARY)
    limits = rig.limits
    assert rig.bit_d_m == pytest.approx(0.229)
    assert (limits.feed_force_min_n.value, limits.feed_force_max_n.value) == pytest.approx(
        (71.2e3, 155.7e3)
    )
    assert "B03_p15" in limits.feed_force_max_n.source
    assert limits.rot_speed_max_rad_s.value == pytest.approx(units.rpm_to_rad_s(120))
    assert limits.torque_max_nm.source == "scenario"
    assert rig.control == pytest.approx(
        {"feed_force_n": 140e3, "rot_speed_rad_s": units.rpm_to_rad_s(90)}
    )
    assert rig.flushing == "air"


def test_mixing_motor_options_is_an_error() -> None:
    # OMS160 gives 700 N·m but only 225 rpm; 400 rpm belongs to OMS80.
    with pytest.raises(EquipmentError, match=r"rotation speed 400 rpm.*225 rpm.*OMS160.*A02"):
        resolve(JUMBO, motor="OMS160", control={"rpm": 400})
    with pytest.raises(EquipmentError, match=r"rotation speed \(400 rpm\).*280 rpm.*A01"):
        resolve(JUMBO, limits={"torque_max_nm": 700, "rpm_max": 400})
    with pytest.raises(EquipmentError, match=r"torque \(700 N·m\).*625 N·m.*A01"):
        resolve(JUMBO, limits={"torque_max_nm": 700})
    with pytest.raises(EquipmentError, match=r"rotation speed \(400 rpm\).*225 rpm.*OMS160"):
        resolve(JUMBO, motor="OMS160", limits={"torque_max_nm": 700, "rpm_max": 400})
    with pytest.raises(EquipmentError, match="'OMS200' is not an option"):
        resolve(JUMBO, motor="OMS200")
    # Each bundle on its own is fine.
    fast = resolve(JUMBO, motor="OMS80", control={"rpm": 400})
    assert fast.limits.torque_max_nm.value == 400
    strong = resolve(JUMBO, motor="OMS160", control={"rpm": 200})
    assert strong.limits.torque_max_nm.value == 700
    assert resolve(JUMBO).limits.torque_max_nm.value == 625  # the profile carries OMS125


def test_rotary_profile_without_torque_needs_a_torque_limit() -> None:
    with pytest.raises(EquipmentError, match=r"limits.torque_max_nm is required.*eq. H5"):
        resolve(ROTARY, limits={"torque_max_nm": None})
    # 112 kW at 160 rpm leaves about 6.68 kN·m whatever the torque limit is.
    limits = resolve(ROTARY, limits={"torque_max_nm": 20000}).limits
    assert limits.rot_power_max_w.value == pytest.approx(112e3)
    assert float(limits.torque_avail_nm(units.rpm_to_rad_s(160))) == pytest.approx(6684.5, abs=0.1)
    assert float(limits.torque_avail_nm(units.rpm_to_rad_s(30))) == pytest.approx(20000)
    assert np.isfinite(limits.torque_avail_nm(0.0))


def test_feed_force_outside_the_tool_region_is_an_error() -> None:
    with pytest.raises(EquipmentError, match=r"feed force 200 kN.*155.7 kN.*RR_200-229_X30S30"):
        resolve(ROTARY, control={"feed_force_kn": 200})
    with pytest.raises(EquipmentError, match=r"feed force 50 kN is below.*71.2 kN"):
        resolve(ROTARY, control={"feed_force_kn": 50})
    with pytest.raises(EquipmentError, match=r"rotation speed 140 rpm.*120 rpm"):
        resolve(ROTARY, control={"rpm": 140})


def test_hole_diameter_must_fit_rig_and_tool() -> None:
    with pytest.raises(EquipmentError, match=r"hole diameter 251 mm.*229 mm.*RR_200-229"):
        resolve(ROTARY, tool={"bit_d_mm": 251})
    with pytest.raises(EquipmentError, match=r"hole diameter 76 mm.*64 mm.*DD422i"):
        resolve(JUMBO, tool={"bit_d_mm": 76})
    assert resolve(ROTARY, tool={"id": None, "bit_d_mm": 251}).bit_d_m == pytest.approx(0.251)


def test_pull_down_limit_does_not_include_the_bit_load_rating() -> None:
    # 26,308 kg (about 258 kN) is a different limit from the 222 kN pull-down.
    heavy = {"id": "RR_200-229_X60S60", "bit_d_mm": 229}
    limits = resolve(ROTARY, tool=heavy, control={"feed_force_kn": 200, "rpm": 80}).limits
    assert limits.feed_force_max_n.value == pytest.approx(222e3)
    assert "DR410i_MRH10" in limits.feed_force_max_n.source
    with pytest.raises(EquipmentError, match=r"feed force 230 kN.*222 kN.*A06_p2"):
        resolve(ROTARY, tool=heavy, control={"feed_force_kn": 230, "rpm": 80})


def test_empty_region_and_widening_site_limits_are_errors() -> None:
    with pytest.raises(EquipmentError, match="allowed region is empty"):
        resolve(ROTARY, limits={"feed_force_max_kn": 60})
    with pytest.raises(EquipmentError, match=r"feed force \(300 kN\) exceeds.*222 kN"):
        resolve(ROTARY, limits={"feed_force_max_kn": 300})
    narrowed = resolve(ROTARY, limits={"feed_force_max_kn": 150, "rpm_max": 100})
    assert narrowed.limits.feed_force_max_n.value == pytest.approx(150e3)
    assert narrowed.limits.feed_force_max_n.source == "scenario"
    assert narrowed.limits.rot_speed_max_rad_s.value == pytest.approx(units.rpm_to_rad_s(100))


def test_percussion_pressure_limits() -> None:
    with pytest.raises(EquipmentError, match=r"percussion pressure 230 bar.*220 bar.*A01"):
        resolve(JUMBO, control={"percussion_pressure_bar": 230})
    surface = {
        "config_id": "S1",
        "profile": "DP1500i_S5",
        "method": "TH",
        "tool": {"bit_d_mm": 102},
        "control": {"percussion_pressure_bar": 80, "feed_pressure_bar": 60, "rpm": 80},
        "assumed": {"impact": {"freq_rated_hz": 38, "energy_rated_j": 870}},
    }
    with pytest.raises(EquipmentError, match=r"percussion pressure 80 bar is below.*90 bar"):
        resolve(surface)
    with pytest.raises(EquipmentError, match="rated point of the hammer is incomplete"):
        resolve({**surface, "assumed": {}}, control={"percussion_pressure_bar": 150})


def test_feed_pressure_is_checked_as_a_force() -> None:
    rig = resolve(JUMBO)
    force = nominal_feed_force_n(rig.nominal.feed, 60e5)
    assert force == pytest.approx(0.9 * (60e5 * 20e-4 - 15e5 * 12e-4))  # eqs. A1, A2
    with pytest.raises(EquipmentError, match=r"feed force .* kN is above the limit 25 kN"):
        resolve(JUMBO, control={"feed_pressure_bar": 160})


def test_tool_kind_must_fit_the_method() -> None:
    with pytest.raises(EquipmentError, match="is a dth_hammer"):
        resolve(ROTARY, tool={"id": "ROK_600A", "bit_d_mm": 165})


# ------------------------------------------------------------- nominal, actual, assumed


def test_every_default_is_marked_as_assumed() -> None:
    defaults = assumed_defaults()
    assert set(defaults) == {"TH", "DTH", "ROTARY", "sensors"}
    assert all(block["assumed"] is True for block in defaults.values())
    rig = resolve(ROTARY)
    assert rig.provenance["feed.area_a_m2"] == {"source": "assumed default", "assumed": True}
    assert all(item["assumed"] for item in rig.provenance.values())
    assert all(spec.assumed for spec in rig.sensors.values())


def test_published_values_are_not_marked_as_assumed() -> None:
    rig = resolve(JUMBO)
    assert rig.nominal.impact.energy_rated_j == pytest.approx(25e3 / 93)
    assert rig.nominal.impact.freq_rated_hz == 93
    assert rig.provenance["impact.freq_rated_hz"] == {"source": "A01_p5+A02_p2", "assumed": False}
    assert rig.provenance["impact.pressure_rated_bar"]["assumed"] is True  # rated point assumed
    assert rig.provenance["impact.contact_eta_max"]["assumed"] is True


def test_scenario_overrides_stay_assumed_and_actual_values_differ_from_nominal() -> None:
    rig = resolve(
        JUMBO,
        assumed={"feed": {"area_a_m2": 0.0025}, "string": {"rod_mass_kg_per_m": 9.0}},
        actual={"feed": {"efficiency": 0.8}},
        string={"first_rod_length_m": 4.3, "rod_length_m": 3.7},
        sensors={"gain": {"p_rot_in": 0.95}},
    )
    assert rig.nominal.feed.area_a_m2 == rig.actual.feed.area_a_m2 == 0.0025
    assert rig.provenance["feed.area_a_m2"] == {"source": "scenario (assumed)", "assumed": True}
    assert (rig.nominal.feed.efficiency, rig.actual.feed.efficiency) == (0.9, 0.8)
    assert rig.nominal.string.rod_mass_kg_per_m == 9.0
    assert (rig.nominal.string.first_rod_length_m, rig.nominal.string.rod_length_m) == (4.3, 3.7)
    assert rig.sensors["p_rot_in"].gain == 0.95 and rig.sensors["p_feed_A"].gain == 1.0
    with pytest.raises(EquipmentError, match="unknown channels"):
        resolve(JUMBO, sensors={"gain": {"torque": 1.1}})


def test_unknown_assumed_key_is_rejected_by_the_schema() -> None:
    with pytest.raises(ValidationError, match="area_c_m2"):
        EquipmentEntry.model_validate({**ROTARY, "assumed": {"feed": {"area_c_m2": 1.0}}})


def test_schema_1_rigs_resolve_without_profile_or_torque_limit(bench_raw: dict[str, Any]) -> None:
    bench_raw["rigs"][0]["limits"] = {}
    cfg = Scenario.model_validate(bench_raw)
    rig = cfg.rig_configs()[0]
    assert rig.profile is None and rig.tool is None
    assert rig.limits.torque_max_nm is None
    assert rig.nominal.feed.includes_weight is True
    assert np.isinf(rig.limits.torque_avail_nm(9.42))


def test_scenario_validation_reports_the_configuration_and_the_source() -> None:
    raw = kit_raw()
    raw["equipment"][0]["control"]["feed_force_kn"] = 200
    with pytest.raises(ValidationError, match=r"equipment\[0\] \(R1-A\).*B03_p15"):
        Scenario.model_validate(raw)


# ------------------------------------------------------------------------------- CLI


def test_cli_lists_profiles_and_tools() -> None:
    result = CliRunner().invoke(app, ["equipment"])
    assert result.exit_code == 0
    assert "DR410i_MRH10\tROTARY\t152-251\t222\t160\t\t\tA06_p2" in result.output
    assert "RR_200-229_X30S30\trotary_bit\t200-229\t71.2-155.7\t75-120\tB03_p15" in result.output


def test_cli_shows_one_profile() -> None:
    result = CliRunner().invoke(app, ["equipment", "--profile", "DD422i_RD525_OMS125"])
    assert result.exit_code == 0
    assert "impact power     25 kW" in result.output
    assert "motor option OMS160: 700 N·m at 175 bar, max 225 rpm" in result.output
    rotary = CliRunner().invoke(app, ["equipment", "--profile", "DR410i_MRH10"])
    assert "torque           (not published)" in rotary.output
    assert "+ rot_power: 112 kW" in rotary.output
    assert CliRunner().invoke(app, ["equipment", "--profile", "nope"]).exit_code == 1


def test_cli_checks_the_limit_region_of_a_scenario(tmp_path) -> None:
    import yaml

    path = tmp_path / "kit.yaml"
    path.write_text(yaml.safe_dump(kit_raw()), encoding="utf-8")
    result = CliRunner().invoke(app, ["equipment", "--scenario", str(path)])
    assert result.exit_code == 0, result.output
    assert "R1-A: ROTARY, profile DR410i_MRH10, tool RR_200-229_X30S30, bit 229 mm" in result.output
    assert "max 155.7 kN (tool RR_200-229_X30S30, B03_p15)" in result.output
    assert "rot. power  max 112 kW (profile DR410i_MRH10, A06_p2)" in result.output
    assert "available torque at 90 rpm (eq. H5): 11883.6 N·m" in result.output
    raw = kit_raw()
    raw["equipment"][0]["tool"]["bit_d_mm"] = 251
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    failed = CliRunner().invoke(app, ["equipment", "--scenario", str(path)])
    assert failed.exit_code == 1
    assert "hole diameter 251 mm is above the limit 229 mm" in failed.output
