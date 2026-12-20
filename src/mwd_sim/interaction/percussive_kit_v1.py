"""``kit_v1`` percussive model for top hammer and DTH (docs/PHYSICS.md §9.2: eq. M2
proposed, eq. M3 assumed).

Pure functions in SI units, and the model class that applies them to rock samples.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import ArrayLike

from mwd_sim import units
from mwd_sim.config import PercussiveKitConfig, RockMapConfig, UnitCoefficients
from mwd_sim.geology.grid import RockSamples
from mwd_sim.interaction.base import BitLoad, BitResponse, ModelMethod, ToolState
from mwd_sim.interaction.energy import area_m2
from mwd_sim.interaction.rock_map import map_coefficients
from mwd_sim.mechanics.impact import gauge_travel_m


def index_factor(s_gauge_m: ArrayLike, s_opt_m: float, sigma_s_m: float) -> np.ndarray:
    """Indexing factor (eq. M2): ``exp(−(s_gauge − s_opt)² / (2·σ_s²))``.

    A gauge travel that cannot be formed (no blows) gives 0.
    """
    s = np.asarray(s_gauge_m, dtype=float)
    factor = np.exp(-np.square(s - s_opt_m) / (2.0 * sigma_s_m**2))
    return np.where(np.isfinite(s), factor, 0.0)


def blow_volume_m3(
    e_abs_j: ArrayLike,
    e_threshold_j: ArrayLike,
    s_break_pa: ArrayLike,
    g_index: ArrayLike = 1.0,
    eta_clear: ArrayLike = 1.0,
    eta_wear: ArrayLike = 1.0,
) -> np.ndarray:
    """Rock volume broken by one blow (eq. M2):
    ``V_blow = max(0, E_abs − E_threshold)·g_index·η_clear·η_wear / S_break``."""
    excess = np.maximum(
        np.asarray(e_abs_j, dtype=float) - np.asarray(e_threshold_j, dtype=float), 0.0
    )
    return (
        excess
        * np.asarray(g_index, dtype=float)
        * np.asarray(eta_clear, dtype=float)
        * np.asarray(eta_wear, dtype=float)
        / np.asarray(s_break_pa, dtype=float)
    )


def penetration_rate_m_s(freq_hz: ArrayLike, v_blow_m3: ArrayLike, bit_d_m: float) -> np.ndarray:
    """Penetration rate (eq. M2): ``v = f·V_blow / A``."""
    return np.asarray(freq_hz, dtype=float) * np.asarray(v_blow_m3, dtype=float) / area_m2(bit_d_m)


def bit_torque_nm(
    wob_n: ArrayLike, bit_d_m: float, mu_perc: float, torque_wall_nm: ArrayLike = 0.0
) -> np.ndarray:
    """Bit torque of a percussive bit (eq. M3, assumed): ``μ_perc·WOB·D / 2 + T_wall``."""
    wob = np.maximum(np.asarray(wob_n, dtype=float), 0.0)
    return mu_perc * wob * bit_d_m / 2.0 + np.asarray(torque_wall_nm, dtype=float)


@dataclass(frozen=True)
class PercussiveKitModel:
    """Eqs. M2 and M3 with the rock mapping of §9.3."""

    method: ModelMethod = "top_hammer"
    config: PercussiveKitConfig = PercussiveKitConfig()
    rock_map: RockMapConfig = RockMapConfig()
    unit_coefficients: Sequence[UnitCoefficients] = field(default_factory=tuple)
    name: str = "kit_v1"

    def respond(self, rock: RockSamples, load: BitLoad, tool: ToolState) -> BitResponse:
        if load.impact_energy_j is None or load.impact_freq_hz is None:
            raise ValueError("the percussive model needs the absorbed blow energy and frequency")
        c = self.config
        d = tool.bit_d_m
        k = map_coefficients(rock, d, self.rock_map, self.unit_coefficients)
        omega = np.asarray(load.rot_speed_rad_s, dtype=float)
        freq = np.asarray(load.impact_freq_hz, dtype=float)
        if c.g_index:
            g_index = index_factor(
                gauge_travel_m(d, omega, freq), c.s_opt_frac * d, c.sigma_s_frac * d
            )
        else:
            g_index = np.ones(np.broadcast(omega, freq).shape)
        # Without rotation the bit keeps striking the same indentations: no advance.
        g_index = np.where(omega > 0, g_index, 0.0)
        v_blow = blow_volume_m3(
            load.impact_energy_j,
            k.e_threshold_j,
            k.s_break_pa,
            g_index,
            tool.eta_clear,
            tool.eta_wear,
        )
        return BitResponse(
            rop_m_s=penetration_rate_m_s(freq, v_blow, d),
            torque_req_nm=bit_torque_nm(load.wob_n, d, c.mu_perc) + np.zeros(len(rock)),
            params={
                "s_break_MPa": units.pa_to_mpa(k.s_break_pa),
                "e_threshold_J": k.e_threshold_j,
            },
            abrasivity=k.i_abr,
        )
