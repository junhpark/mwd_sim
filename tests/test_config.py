from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from mwd_sim.config import EffectsConfig, Scenario, load_scenario

from .conftest import SCENARIO_DIR, SCENARIO_FILES


@pytest.mark.parametrize("name", SCENARIO_FILES)
def test_example_scenarios_validate(name: str) -> None:
    cfg = load_scenario(SCENARIO_DIR / name)
    assert cfg.name == name.removesuffix(".yaml")
    assert len(cfg.rigs) == 2


def test_defaults_follow_physics_doc(bench_raw: dict[str, Any], drift_raw: dict[str, Any]) -> None:
    rotary = Scenario.model_validate(bench_raw).rigs[0]
    assert (rotary.torque_c1, rotary.torque_c2) == (0.04, 1.0)
    assert (rotary.air_pressure0_bar, rotary.air_k_bar_per_m_per_min) == (3.0, 0.5)
    drift_raw["rigs"][0].pop("rod_length_m")
    drift_raw["rigs"][0].pop("limits")
    perc = Scenario.model_validate(drift_raw).rigs[0]
    assert perc.rod_length_m == 3.66
    assert perc.limits.max_feed_speed_m_per_min == 6.0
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
    cfg = Scenario.model_validate(drift_raw)
    assert cfg.logging.interval_for("percussive") == 0.02
    assert cfg.logging.interval_for("rotary") == 0.1
    assert cfg.samples_per_record("percussive") == 2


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
    with pytest.raises(ValidationError, match="multiple"):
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
    assert not any(getattr(effects, name).enabled for name in EffectsConfig.model_fields)
