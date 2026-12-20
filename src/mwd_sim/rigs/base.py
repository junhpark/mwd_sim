"""Common rig interface (docs/v0/ARCHITECTURE.md §4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

import numpy as np

from mwd_sim.geology.grid import RockSamples

PR_KEY = "pr_m_per_s"
RigKind = Literal["rotary", "percussive"]


@dataclass(frozen=True)
class Channel:
    """One logged channel: SI key in the response dict, output column, SI -> output scale."""

    key: str
    column: str
    scale: float


class Rig(Protocol):
    """A drilling method behind a common interface.

    ``response`` is a pure function of the rock samples and the control variables.
    State (wear, clock) and randomness live in ``mwd_sim.drilling``.
    """

    id: str
    kind: RigKind
    operator_id: str
    control_names: tuple[str, ...]  # SI keys, e.g. ("feed_force_n", "rot_speed_rps")
    channel_names: tuple[str, ...]  # output column names
    channels: tuple[Channel, ...]
    setpoints: dict[str, float]  # SI value of each control
    sensor_gain: dict[str, float]  # by output column name
    max_feed_speed_m_per_s: float
    rod_length_m: float | None  # rod changes happen at multiples of this depth
    void_reduced_keys: tuple[str, ...]  # channels that drop to a fraction in a void
    fracture_noisy_keys: tuple[str, ...]  # channels whose noise grows with fracturing

    def response(self, rock: RockSamples, controls: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
        """Ideal response in SI units, before wear, limits and noise."""
        ...

    def limit_controls(
        self, rock: RockSamples, controls: dict[str, np.ndarray]
    ) -> dict[str, np.ndarray]:
        """Controls reduced where the ideal response would exceed a rig limit."""
        ...

    def specific_energy_pa(self, rock: RockSamples, response: dict[str, np.ndarray]) -> np.ndarray:
        """Specific energy (J/m^3 = Pa) for a response; NaN where the bit does not advance."""
        ...


@dataclass
class RigState:
    """Carried from hole to hole in drilling order."""

    bit_id: int = 1
    bit_drilled_m: float = 0.0
    bit_abrasive_m: float = 0.0
    clock_s: float = 0.0
    bit_life_m: float = float("inf")
    holes_drilled: int = 0
