"""Drilling models behind a common interface."""

from __future__ import annotations

from mwd_sim.config import PercussiveRigConfig, RotaryRigConfig
from mwd_sim.rigs.base import PR_KEY, Channel, Rig, RigState
from mwd_sim.rigs.percussive import PercussiveRig
from mwd_sim.rigs.rotary import RotaryRig

__all__ = ["PR_KEY", "Channel", "PercussiveRig", "Rig", "RigState", "RotaryRig", "make_rig"]


def make_rig(cfg: RotaryRigConfig | PercussiveRigConfig) -> Rig:
    """Build the rig model for a rig config."""
    if isinstance(cfg, RotaryRigConfig):
        return RotaryRig(cfg)
    return PercussiveRig(cfg)
