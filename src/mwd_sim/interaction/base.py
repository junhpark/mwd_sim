"""Interface of the rock-bit interaction models (docs/ARCHITECTURE.md §8).

A model is a pure function of the rock samples, the load that reaches the bit and the
tool state. Engines build the load and call ``respond``; state and randomness live in
the engines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

from numpy.typing import ArrayLike

from mwd_sim.geology.grid import RockSamples

ModelMethod = Literal["rotary", "top_hammer", "dth"]
MODEL_METHOD: dict[str, ModelMethod] = {"ROTARY": "rotary", "TH": "top_hammer", "DTH": "dth"}


@dataclass(frozen=True)
class BitLoad:
    """What reaches the bit. SI units, arrays or scalars."""

    wob_n: ArrayLike
    rot_speed_rad_s: ArrayLike
    impact_energy_j: ArrayLike | None = None  # absorbed energy per blow; None for rotary
    impact_freq_hz: ArrayLike | None = None


@dataclass(frozen=True)
class ToolState:
    bit_d_m: float
    eta_clear: ArrayLike = 1.0
    eta_wear: ArrayLike = 1.0


@dataclass(frozen=True)
class BitResponse:
    rop_m_s: ArrayLike  # new penetration only
    torque_req_nm: ArrayLike  # NaN where the model has no bit torque
    params: dict[str, ArrayLike] = field(default_factory=dict)  # coefficients used -> truth
    abrasivity: ArrayLike | None = None  # relative abrasivity I_abr for the wear (eq. C4)


class InteractionModel(Protocol):
    name: str  # "simple_v0" | "kit_v1"
    method: ModelMethod

    def respond(self, rock: RockSamples, load: BitLoad, tool: ToolState) -> BitResponse:
        """Pure function: no state, no randomness."""
        ...
