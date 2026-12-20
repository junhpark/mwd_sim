"""``kit_v1`` rotary roller-cone model (docs/PHYSICS.md §9.1, eq. M1, proposed).

Pure functions in SI units, and the model class that applies them to rock samples.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import ArrayLike

from mwd_sim import units
from mwd_sim.config import RockMapConfig, RotaryKitConfig, UnitCoefficients
from mwd_sim.geology.grid import RockSamples
from mwd_sim.interaction.base import BitLoad, BitResponse, ModelMethod, ToolState
from mwd_sim.interaction.energy import area_m2
from mwd_sim.interaction.rock_map import map_coefficients


def load_ratio(wob_n: ArrayLike, f0_n: ArrayLike, f_ref_n: ArrayLike) -> np.ndarray:
    """Dimensionless load above the indentation threshold (eq. M1):
    ``x = max(0, (WOB − F0) / F_ref)``."""
    wob = np.asarray(wob_n, dtype=float)
    return np.maximum((wob - np.asarray(f0_n, dtype=float)) / np.asarray(f_ref_n, dtype=float), 0.0)


def penetration_per_rev_m(
    x: ArrayLike,
    d0_m: float,
    a: float,
    b: float,
    eta_clear: ArrayLike = 1.0,
    eta_wear: ArrayLike = 1.0,
    g_speed: ArrayLike = 1.0,
) -> np.ndarray:
    """Penetration per revolution (eq. M1):
    ``d_rev = d0·x^a / (1 + b·x^a) · g_speed · η_clear · η_wear``.

    It saturates at ``d0 / b`` for a large load.
    """
    xa = np.asarray(x, dtype=float) ** a
    return (
        d0_m
        * xa
        / (1.0 + b * xa)
        * np.asarray(g_speed, dtype=float)
        * np.asarray(eta_clear, dtype=float)
        * np.asarray(eta_wear, dtype=float)
    )


def penetration_rate_m_s(rot_speed_rad_s: ArrayLike, d_rev_m: ArrayLike) -> np.ndarray:
    """Penetration rate (eq. M1): ``v = n·d_rev`` with ``n`` in revolutions per second."""
    return units.rad_s_to_rps(rot_speed_rad_s) * np.asarray(d_rev_m, dtype=float)


def required_torque_nm(
    wob_n: ArrayLike,
    bit_d_m: float,
    k_cut_pa: ArrayLike,
    d_rev_m: ArrayLike,
    mu_roll: float,
    torque_debris_nm: ArrayLike = 0.0,
) -> np.ndarray:
    """Torque that the bit needs (eq. M1):
    ``T_req = μ_roll·WOB·D / 2 + k_cut·A·d_rev / (2π) + T_debris``."""
    wob = np.maximum(np.asarray(wob_n, dtype=float), 0.0)
    cutting = (
        np.asarray(k_cut_pa, dtype=float)
        * area_m2(bit_d_m)
        * np.asarray(d_rev_m, dtype=float)
        / (2.0 * np.pi)
    )
    return mu_roll * wob * bit_d_m / 2.0 + cutting + np.asarray(torque_debris_nm, dtype=float)


@dataclass(frozen=True)
class RotaryKitModel:
    """Eq. M1 with the rock mapping of §9.3."""

    config: RotaryKitConfig = RotaryKitConfig()
    rock_map: RockMapConfig = RockMapConfig()
    unit_coefficients: Sequence[UnitCoefficients] = field(default_factory=tuple)
    name: str = "kit_v1"
    method: ModelMethod = "rotary"

    def respond(self, rock: RockSamples, load: BitLoad, tool: ToolState) -> BitResponse:
        c = self.config
        k = map_coefficients(rock, tool.bit_d_m, self.rock_map, self.unit_coefficients)
        x = load_ratio(load.wob_n, k.f0_n, k.f_ref_n)
        d_rev = penetration_per_rev_m(x, c.d0_m, c.a, c.b, tool.eta_clear, tool.eta_wear)
        omega = np.asarray(load.rot_speed_rad_s, dtype=float)
        torque = required_torque_nm(load.wob_n, tool.bit_d_m, k.k_cut_pa, d_rev, c.mu_roll)
        return BitResponse(
            rop_m_s=penetration_rate_m_s(omega, d_rev),
            torque_req_nm=torque,
            params={"f0_N": k.f0_n, "k_cut_MPa": units.pa_to_mpa(k.k_cut_pa)},
            abrasivity=k.i_abr,
        )
