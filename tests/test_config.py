from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from mwd_sim.config import EffectsConfig, Scenario, ScenarioV1, load_scenario

from .conftest import SCENARIO_DIR, SCENARIO_FILES, V0_SCENARIO_DIR


@pytest.mark.parametrize("name", SCENARIO_FILES)
def test_example_scenarios_validate(name: str) -> None:
    cfg = load_scenario(SCENARIO_DIR / name)
    assert cfg.name == name.removesuffix(".yaml")
    assert len(cfg.equipment) == 2
    assert cfg.schema_version == 2
    assert cfg.interaction.model == "kit_v1"
    assert all(entry.profile is not None for entry in cfg.equipment)


@pytest.mark.parametrize("name", SCENARIO_FILES)
def test_schema_1_example_scenarios_validate(name: str) -> None:
    cfg = load_scenario(V0_SCENARIO_DIR / name)
    assert cfg.name == name.removesuffix(".yaml")
    assert len(cfg.equipment) == 2
    assert cfg.schema_version == 2  # converted on reading
    assert cfg.interaction.model == "simple_v0"
    assert all(entry.profile is None for entry in cfg.equipment)


def test_defaults_follow_physics_doc(bench_raw: dict[str, Any], drift_raw: dict[str, Any]) -> None:
    rotary = Scenario.model_validate(bench_raw).equipment[0].simple_v0
    assert (rotary.torque_c1, rotary.torque_c2) == (0.04, 1.0)
    assert (rotary.air_pressure0_bar, rotary.air_k_bar_per_m_per_min) == (3.0, 0.5)
    drift_raw["rigs"][0].pop("rod_length_m")
    drift_raw["rigs"][0].pop("limits")
    entry = Scenario.model_validate(drift_raw).equipment[0]
    perc = entry.simple_v0
    assert entry.string.rod_length_m == 3.66
    assert entry.limits.feed_speed_max_m_per_min == 6.0
    assert (perc.blow_energy_ref_j, perc.blow_freq_ref_hz, perc.pressure_ref_bar) == (300, 60, 200)
    assert (perc.efficiency0, perc.joint_loss) == (0.70, 0.04)
    assert (perc.feed_ratio_opt, perc.feed_match_width, perc.k_se) == (0.40, 0.35, 1.6)
    effects = EffectsConfig()
    assert (effects.bit_wear.w_max, effects.bit_wear.wear_length_m) == (0.35, 300.0)
    assert effects.bit_wear.bit_life_m == 1500.0
    assert effects.sensor_noise.noise_cv == 0.05
    assert effects.fracture.pr_gain == 0.5


def test_default_logging_interval_depends_on_rig_kind(drift_raw: dict[str, Any]) -> None:
    drift_raw.pop("logging")
    v1 = ScenarioV1.model_validate(drift_raw)
    assert v1.logging.interval_m is None
    cfg = Scenario.model_validate(drift_raw)
    assert cfg.interval_for(cfg.equipment[0]) == 0.02
    assert cfg.samples_per_record(cfg.equipment[0]) == 2
    drift_raw["rigs"][0] = {
        "id": "R9",
        "kind": "rotary",
        "bit_diameter_mm": 251,
        "setpoints": {"feed_force_kn": 250, "rpm": 90},
    }
    drift_raw["simulation"] = {"dz_sim_m": 0.02}
    mixed = Scenario.model_validate(drift_raw)
    assert [mixed.interval_for(entry) for entry in mixed.equipment] == [0.1, 0.02]


def test_negative_strength_is_rejected(bench_raw: dict[str, Any]) -> None:
    bench_raw["geology"]["units"]["soft"]["ucs_mean_mpa"] = -5
    with pytest.raises(ValidationError, match="ucs_mean_mpa"):
        Scenario.model_validate(bench_raw)


def test_unknown_rig_kind_is_rejected(bench_raw: dict[str, Any]) -> None:
    bench_raw["rigs"][0]["kind"] = "laser"
    with pytest.raises(ValidationError, match="kind"):
        Scenario.model_validate(bench_raw)


def test_layers_thicker_than_domain_are_rejected(bench_raw: dict[str, Any]) -> None:
    bench_raw["geology"]["layering"]["sequence"][1]["thickness_m"] = 14
    with pytest.raises(ValidationError, match="domain height"):
        Scenario.model_validate(bench_raw)


def test_unknown_layer_unit_is_rejected(bench_raw: dict[str, Any]) -> None:
    bench_raw["geology"]["layering"]["sequence"][0]["unit"] = "granite"
    with pytest.raises(ValidationError, match="granite"):
        Scenario.model_validate(bench_raw)


def test_missing_thickness_above_last_layer_is_rejected(bench_raw: dict[str, Any]) -> None:
    bench_raw["geology"]["layering"]["sequence"][0].pop("thickness_m")
    with pytest.raises(ValidationError, match="thickness_m is required"):
        Scenario.model_validate(bench_raw)


def test_unknown_field_is_rejected(bench_raw: dict[str, Any]) -> None:
    bench_raw["rigs"][0]["bit_diametre_mm"] = 251
    with pytest.raises(ValidationError, match="bit_diametre_mm"):
        Scenario.model_validate(bench_raw)


def test_duplicate_rig_ids_are_rejected(bench_raw: dict[str, Any]) -> None:
    bench_raw["rigs"][1]["id"] = "R1"
    with pytest.raises(ValidationError, match="duplicate"):
        Scenario.model_validate(bench_raw)


def test_unknown_sensor_gain_channel_is_rejected(bench_raw: dict[str, Any]) -> None:
    bench_raw["rigs"][1]["sensor_gain"] = {"torque": 1.1}
    with pytest.raises(ValidationError, match="sensor_gain"):
        Scenario.model_validate(bench_raw)


def test_logging_interval_must_be_multiple_of_dz(bench_raw: dict[str, Any]) -> None:
    bench_raw["logging"]["interval_m"] = 0.05
    with pytest.raises(ValidationError, match="whole multiple"):
        Scenario.model_validate(bench_raw)


def test_grid_size_must_be_multiple_of_cell(bench_raw: dict[str, Any]) -> None:
    bench_raw["geology"]["grid"]["cell_m"] = [1.0, 1.0, 0.3]
    with pytest.raises(ValidationError, match="multiple of cell_m"):
        Scenario.model_validate(bench_raw)


def test_dump_round_trip(bench_raw: dict[str, Any]) -> None:
    cfg = Scenario.model_validate(bench_raw)
    dumped = cfg.to_dict()
    assert "class" in dumped["geology"]["units"]["soft"]
    assert Scenario.model_validate(dumped) == cfg


def test_all_effects_can_be_disabled() -> None:
    effects = EffectsConfig.all_disabled()
    toggles = [name for name in EffectsConfig.model_fields if name != "injections"]
    assert len(toggles) == 10
    assert not any(getattr(effects, name).enabled for name in toggles)
    assert effects.injections == []


# ------------------------------------------------------------------- schema 2


def test_schema_1_is_converted_to_schema_2(bench_raw: dict[str, Any]) -> None:
    cfg = Scenario.model_validate(bench_raw)
    assert cfg.interaction.model == "simple_v0"
    assert cfg.seeds.model_dump() == {"geology": 42, "operation": 42, "sensor": 42}
    assert (cfg.pattern.theta_deg, cfg.pattern.az_deg) == (0.0, 0.0)  # dip 90 = vertical down
    assert cfg.engine.dz_m == 0.02
    first, second = cfg.equipment
    assert (first.config_id, first.method, first.profile) == ("R1", "ROTARY", None)
    assert first.control.feed_force_kn == 250 and first.control.rpm == 90
    assert first.limits.torque_max_nm == 15000
    assert first.assumed.feed.includes_weight is True
    assert first.string.rod_length_m is None
    assert second.simple_v0.pr_scale == 0.9
    assert second.sensors.gain == {"p_rot_in": 1.08}
    assert cfg.effects.rod_change.n_samples == 3


def test_schema_1_percussive_rig_becomes_a_top_hammer_entry(drift_raw: dict[str, Any]) -> None:
    cfg = Scenario.model_validate(drift_raw)
    assert (cfg.pattern.theta_deg, cfg.pattern.az_deg) == (90.0, 90.0)  # horizontal, east
    entry = cfg.equipment[1]
    assert entry.method == "TH"
    assert entry.control.percussion_pressure_bar == 190
    assert entry.control.feed_pressure_bar == 85
    assert entry.string.rod_length_m == 4.3
    assert entry.sensors.gain == {"p_rot_in": 0.95}
    assert (entry.sensors.calib_wob, entry.sensors.calib_torque) == (False, False)
    drift_raw["rigs"][0]["hammer"] = "dth"
    assert Scenario.model_validate(drift_raw).equipment[0].method == "DTH"


def schema2_raw(bench_raw: dict[str, Any]) -> dict[str, Any]:
    return Scenario.model_validate(bench_raw).to_dict()


def test_seeds_default_to_the_geology_seed(bench_raw: dict[str, Any]) -> None:
    raw = schema2_raw(bench_raw)
    raw["seeds"] = {"geology": 5}
    assert Scenario.model_validate(raw).seeds.model_dump() == {
        "geology": 5,
        "operation": 5,
        "sensor": 5,
    }
    raw["seeds"] = {"geology": 5, "operation": 6}
    assert Scenario.model_validate(raw).seeds.model_dump() == {
        "geology": 5,
        "operation": 6,
        "sensor": 5,
    }
    del raw["seeds"]
    raw["seed"] = 9
    cfg = Scenario.model_validate(raw)
    assert cfg.seeds.operation == 9 and cfg.seed == 9
    assert cfg.with_seed(3).seeds.model_dump() == {"geology": 3, "operation": 3, "sensor": 3}


def test_schema_2_rejects_unknown_keys_and_bad_equipment(bench_raw: dict[str, Any]) -> None:
    raw = schema2_raw(bench_raw)
    raw["rigs"] = []
    with pytest.raises(ValidationError, match="rigs"):
        Scenario.model_validate(raw)
    raw = schema2_raw(bench_raw)
    raw["equipment"][1]["config_id"] = "R1"
    with pytest.raises(ValidationError, match="duplicate config_id"):
        Scenario.model_validate(raw)
    raw = schema2_raw(bench_raw)
    raw["equipment"][0]["control"]["feed_pressure_bar"] = 100
    with pytest.raises(ValidationError, match="exactly one of feed_force_kn"):
        Scenario.model_validate(raw)
    raw = schema2_raw(bench_raw)
    raw["equipment"][0]["control"]["percussion_pressure_bar"] = 100
    with pytest.raises(ValidationError, match="does not apply to ROTARY"):
        Scenario.model_validate(raw)
    raw = schema2_raw(bench_raw)
    raw["equipment"][0]["simple_v0"] = {"k_se": 1.6}
    with pytest.raises(ValidationError, match="k_se"):
        Scenario.model_validate(raw)
    raw = schema2_raw(bench_raw)
    raw["engine"]["kind"] = "time_domain"
    with pytest.raises(ValidationError, match="Phase 3"):
        Scenario.model_validate(raw)
    raw = schema2_raw(bench_raw)
    raw["interaction"]["model"] = "kit_v1"
    raw["equipment"][0]["control"]["rpm"] = None
    with pytest.raises(ValidationError, match="rpm is required"):
        Scenario.model_validate(raw)


def test_hole_list_pattern_checks_config_ids(bench_raw: dict[str, Any]) -> None:
    raw = schema2_raw(bench_raw)
    raw["pattern"] = {
        "type": "hole_list",
        "holes": [
            {"collar_m": [10, 10, 16], "theta_deg": 0, "length_m": 5},
            {
                "collar_m": [20, 10, 16],
                "theta_deg": 30,
                "az_deg": 90,
                "length_m": 5,
                "config_id": "R2",
            },
        ],
    }
    cfg = Scenario.model_validate(raw)
    assert cfg.pattern.holes[1].config_id == "R2"
    raw["pattern"]["holes"][1]["config_id"] = "R9"
    with pytest.raises(ValidationError, match="R9"):
        Scenario.model_validate(raw)
