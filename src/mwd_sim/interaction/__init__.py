"""Rock-bit interaction models behind one interface (docs/PHYSICS.md §8)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mwd_sim.interaction.base import (
    MODEL_METHOD,
    BitLoad,
    BitResponse,
    InteractionModel,
    ToolState,
)

if TYPE_CHECKING:
    from mwd_sim.config import Scenario
    from mwd_sim.equipment.rig_config import RigConfig

__all__ = ["BitLoad", "BitResponse", "InteractionModel", "ToolState", "make_model"]


def make_model(rig: RigConfig, cfg: Scenario) -> InteractionModel:
    """Interaction model of one configuration for the model family of the scenario."""
    from mwd_sim.config import SimpleV0Percussive, SimpleV0Rotary
    from mwd_sim.interaction.simple_v0 import SimpleV0PercussiveModel, SimpleV0RotaryModel

    method = MODEL_METHOD[rig.method]
    if cfg.interaction.model == "simple_v0":
        coefficients = rig.entry.simple_v0 if rig.entry is not None else None
        if method == "rotary":
            return SimpleV0RotaryModel(coefficients=coefficients or SimpleV0Rotary())
        return SimpleV0PercussiveModel(
            coefficients=coefficients or SimpleV0Percussive(), method=method
        )
    from mwd_sim.interaction.percussive_kit_v1 import PercussiveKitModel
    from mwd_sim.interaction.rotary_kit_v1 import RotaryKitModel

    names = cfg.geology.unit_names  # unit_id is the index into this tuple
    units_given = tuple(cfg.geology.units[name].coefficients for name in names)
    if method == "rotary":
        return RotaryKitModel(
            config=cfg.interaction.rotary,
            rock_map=cfg.interaction.rock_map,
            unit_coefficients=units_given,
        )
    if "rot_speed_rad_s" not in rig.control:
        raise ValueError(
            f"equipment '{rig.config_id}': control.rpm is required for the kit_v1 "
            f"percussive model (without rotation there is no advance)"
        )
    return PercussiveKitModel(
        method=method,
        config=cfg.interaction.percussive,
        rock_map=cfg.interaction.rock_map,
        unit_coefficients=units_given,
    )
