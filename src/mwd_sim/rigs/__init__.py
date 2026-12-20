"""Drilling models behind a common interface."""

from __future__ import annotations

from mwd_sim.config import (
    EquipmentEntry,
    PercussiveRigConfig,
    RotaryRigConfig,
    SimpleV0Percussive,
    SimpleV0Rotary,
)
from mwd_sim.rigs.base import PR_KEY, Channel, Rig, RigState
from mwd_sim.rigs.percussive import PercussiveRig
from mwd_sim.rigs.rotary import RotaryRig

__all__ = [
    "PR_KEY",
    "Channel",
    "PercussiveRig",
    "Rig",
    "RigState",
    "RotaryRig",
    "legacy_rig_config",
    "make_rig",
]

_GAIN_COLUMNS = {
    "rotary": {
        "rop_m_s": "pr_m_per_min",
        "p_feed_A": "feed_force_kn",
        "rpm": "rpm",
        "p_rot_in": "torque_nm",
        "air_p": "air_pressure_bar",
    },
    "percussive": {
        "rop_m_s": "pr_m_per_min",
        "p_perc": "percussion_pressure_bar",
        "p_feed_A": "feed_pressure_bar",
        "p_rot_in": "rotation_pressure_bar",
        "p_damp": "damping_pressure_bar",
    },
}


def legacy_rig_config(entry: EquipmentEntry) -> RotaryRigConfig | PercussiveRigConfig:
    """Schema 1 rig config for an equipment entry run with ``simple_v0``."""
    gain = {_GAIN_COLUMNS[entry.kind][k]: v for k, v in entry.sensors.gain.items()}
    common = {
        "id": entry.config_id,
        "operator_id": entry.operator_id,
        "bit_diameter_mm": entry.tool.bit_d_mm,
        "sensor_gain": gain,
    }
    limits = {}
    if entry.limits.feed_speed_max_m_per_min is not None:
        limits["max_feed_speed_m_per_min"] = entry.limits.feed_speed_max_m_per_min
    if entry.kind == "rotary":
        coefficients = entry.simple_v0 or SimpleV0Rotary()
        return RotaryRigConfig(
            kind="rotary",
            rod_length_m=entry.string.rod_length_m,
            setpoints={"feed_force_kn": entry.control.feed_force_kn, "rpm": entry.control.rpm},
            limits={**limits, "torque_max_nm": entry.limits.torque_max_nm},
            **common,
            **coefficients.model_dump(),
        )
    coefficients = entry.simple_v0 or SimpleV0Percussive()
    rod = {} if entry.string.rod_length_m is None else {"rod_length_m": entry.string.rod_length_m}
    return PercussiveRigConfig(
        kind="percussive",
        hammer="top" if entry.method == "TH" else "dth",
        setpoints={
            "percussion_pressure_bar": entry.control.percussion_pressure_bar,
            "feed_pressure_bar": entry.control.feed_pressure_bar,
        },
        limits=limits,
        **rod,
        **common,
        **coefficients.model_dump(),
    )


def make_rig(cfg: RotaryRigConfig | PercussiveRigConfig | EquipmentEntry) -> Rig:
    """Build the rig model for a schema 1 rig config or a ``simple_v0`` equipment entry."""
    if isinstance(cfg, EquipmentEntry):
        cfg = legacy_rig_config(cfg)
    if isinstance(cfg, RotaryRigConfig):
        return RotaryRig(cfg)
    return PercussiveRig(cfg)
