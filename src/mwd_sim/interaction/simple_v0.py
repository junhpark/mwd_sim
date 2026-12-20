"""The Phase 1 drilling models: eqs. R1 to R4 and P1 to P5 of docs/v0/PHYSICS.md §3, §4.

Kept next to ``kit_v1`` so that logs made with one model family can be compared with
the other (docs/PHYSICS.md §8). Coefficients and numbers are those of Phase 1.

The rotary model takes the bit force as the feed force of eq. R1. The percussive model
does not use a bit force: the engine passes the delivered energy per blow (eqs. P1,
P2) as ``BitLoad.impact_energy_j`` and the model applies eq. P3.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike

from mwd_sim import units
from mwd_sim.config import SimpleV0Percussive, SimpleV0Rotary
from mwd_sim.geology.grid import RockSamples
from mwd_sim.interaction.base import BitLoad, BitResponse, ModelMethod, ToolState

# ---------------------------------------------------------------- rotary, eqs. R1-R4


def rotary_penetration_rate(
    ucs_pa: ArrayLike,
    feed_force_n: ArrayLike,
    rot_speed_rad_s: ArrayLike,
    bit_d_m: float,
    pr_scale: float = 1.0,
) -> np.ndarray:
    """Penetration rate in m/s (eq. R1, Bauer and Calder 1967).

    The strength term is floored at 1.0 and the result scaled by ``pr_scale``.
    """
    strength_term = np.maximum(61.0 - 28.0 * np.log10(units.pa_to_kpsi(ucs_pa)), 1.0)
    weight_per_inch = units.n_to_klbf(feed_force_n) / units.m_to_inch(bit_d_m)
    pr_ft_per_h = strength_term * weight_per_inch * units.rad_s_to_rpm(rot_speed_rad_s) / 300.0
    return pr_scale * units.ft_per_h_to_m_per_s(pr_ft_per_h)


def rotary_torque(
    pr_m_per_s: ArrayLike,
    feed_force_n: ArrayLike,
    rot_speed_rad_s: ArrayLike,
    bit_d_m: float,
    c1: float,
    c2: float,
) -> np.ndarray:
    """Bit torque in N·m (eq. R2, after Warren 1984)."""
    depth_of_cut_m = np.asarray(pr_m_per_s, dtype=float) / units.rad_s_to_rps(rot_speed_rad_s)
    return (
        np.asarray(feed_force_n, dtype=float)
        * bit_d_m
        * (c1 + c2 * np.sqrt(depth_of_cut_m / bit_d_m))
    )


def bailing_air_pressure(pr_m_per_s: ArrayLike, p0_pa: float, k_pa_s_per_m: float) -> np.ndarray:
    """Bailing air pressure in Pa, gauge (eq. R4)."""
    return p0_pa + k_pa_s_per_m * np.asarray(pr_m_per_s, dtype=float)


@dataclass(frozen=True)
class SimpleV0RotaryModel:
    """Eqs. R1, R2, R4. Wear and clearing scale the penetration rate only; torque and
    air pressure follow the ideal penetration rate, as in Phase 1."""

    coefficients: SimpleV0Rotary = SimpleV0Rotary()
    name: str = "simple_v0"
    method: ModelMethod = "rotary"

    def _ideal(self, rock: RockSamples, load: BitLoad, bit_d_m: float) -> np.ndarray:
        return rotary_penetration_rate(
            rock.ucs_pa, load.wob_n, load.rot_speed_rad_s, bit_d_m, self.coefficients.pr_scale
        )

    def respond(self, rock: RockSamples, load: BitLoad, tool: ToolState) -> BitResponse:
        c = self.coefficients
        ideal = self._ideal(rock, load, tool.bit_d_m)
        torque = rotary_torque(
            ideal, load.wob_n, load.rot_speed_rad_s, tool.bit_d_m, c.torque_c1, c.torque_c2
        )
        rop = ideal * np.asarray(tool.eta_wear, dtype=float) * np.asarray(tool.eta_clear)
        return BitResponse(rop_m_s=rop, torque_req_nm=torque)

    def aux_channels(
        self, rock: RockSamples, load: BitLoad, tool: ToolState, commands: dict[str, np.ndarray]
    ) -> dict[str, np.ndarray]:
        """Model channels beyond rate and torque: bailing air, absolute pressure (eq. R4)."""
        c = self.coefficients
        gauge = bailing_air_pressure(
            self._ideal(rock, load, tool.bit_d_m),
            float(units.bar_to_pa(c.air_pressure0_bar)),
            # bar per (m/min) -> Pa per (m/s)
            c.air_k_bar_per_m_per_min * units.PA_PER_BAR * units.S_PER_MIN,
        )
        return {"air_p": units.gauge_to_abs(gauge)}


# ------------------------------------------------------------ percussive, eqs. P1-P5


def blow_energy_j(percussion_pressure_pa: ArrayLike, c: SimpleV0Percussive) -> np.ndarray:
    """Energy of one blow at the hammer (eq. P1): proportional to the pressure."""
    ratio = np.asarray(percussion_pressure_pa, dtype=float) / units.bar_to_pa(c.pressure_ref_bar)
    return c.blow_energy_ref_j * ratio


def blow_freq_hz(percussion_pressure_pa: ArrayLike, c: SimpleV0Percussive) -> np.ndarray:
    """Blow frequency (eq. P1): proportional to the square root of the pressure."""
    ratio = np.asarray(percussion_pressure_pa, dtype=float) / units.bar_to_pa(c.pressure_ref_bar)
    return c.blow_freq_ref_hz * np.sqrt(ratio)


def joint_transfer(n_joint: ArrayLike, c: SimpleV0Percussive) -> np.ndarray:
    """Share of the energy left after the rod joints (eq. P2): ``(1 - loss)^n``."""
    return (1.0 - c.joint_loss) ** np.asarray(n_joint, dtype=float)


def feed_match(
    feed_pressure_pa: ArrayLike, percussion_pressure_pa: ArrayLike, c: SimpleV0Percussive
) -> np.ndarray:
    """Transfer efficiency at the bit from feed/percussion matching (eq. P2), with ``η₀``."""
    r = np.asarray(feed_pressure_pa, dtype=float) / (
        c.feed_ratio_opt * np.asarray(percussion_pressure_pa, dtype=float)
    )
    return c.efficiency0 * np.exp(-np.square(np.log(r)) / (2.0 * c.feed_match_width**2))


def rotation_pressure(
    feed_pressure_pa: ArrayLike,
    pr_m_per_s: ArrayLike,
    fracture_index: ArrayLike,
    c: SimpleV0Percussive,
) -> np.ndarray:
    """Rotation pressure in Pa (eq. P4)."""
    pr_rel = np.asarray(pr_m_per_s, dtype=float) / units.m_per_min_to_m_per_s(c.pr_ref_m_per_min)
    return (
        units.bar_to_pa(c.rotation_p0_bar)
        + c.rotation_c_feed * np.asarray(feed_pressure_pa, dtype=float)
        + units.bar_to_pa(c.rotation_c_pr_bar) * pr_rel
        + units.bar_to_pa(c.rotation_c_fracture_bar) * np.asarray(fracture_index, dtype=float)
    )


def damping_pressure(
    feed_pressure_pa: ArrayLike, pr_m_per_s: ArrayLike, c: SimpleV0Percussive
) -> np.ndarray:
    """Damping pressure in Pa (eq. P5), not below zero."""
    pr_rel = np.asarray(pr_m_per_s, dtype=float) / units.m_per_min_to_m_per_s(c.pr_ref_m_per_min)
    return np.maximum(
        units.bar_to_pa(c.damping_p0_bar)
        + c.damping_d_feed * np.asarray(feed_pressure_pa, dtype=float)
        - units.bar_to_pa(c.damping_d_pr_bar) * pr_rel,
        0.0,
    )


@dataclass(frozen=True)
class SimpleV0PercussiveModel:
    """Eqs. P3 to P5. ``BitLoad.impact_energy_j`` is the delivered energy per blow."""

    coefficients: SimpleV0Percussive = SimpleV0Percussive()
    method: ModelMethod = "top_hammer"
    name: str = "simple_v0"

    def _ideal(self, rock: RockSamples, load: BitLoad, bit_d_m: float) -> np.ndarray:
        delivered_w = np.asarray(load.impact_energy_j, dtype=float) * np.asarray(
            load.impact_freq_hz, dtype=float
        )
        area = np.pi * bit_d_m**2 / 4.0
        return delivered_w / (area * self.coefficients.k_se * np.asarray(rock.ucs_pa, dtype=float))

    def respond(self, rock: RockSamples, load: BitLoad, tool: ToolState) -> BitResponse:
        ideal = self._ideal(rock, load, tool.bit_d_m)  # eq. P3
        rop = ideal * np.asarray(tool.eta_wear, dtype=float) * np.asarray(tool.eta_clear)
        return BitResponse(rop_m_s=rop, torque_req_nm=np.full(np.shape(rop), np.nan))

    def aux_channels(
        self, rock: RockSamples, load: BitLoad, tool: ToolState, commands: dict[str, np.ndarray]
    ) -> dict[str, np.ndarray]:
        """Rotation and damping pressure (eqs. P4, P5) from the ideal penetration rate."""
        c = self.coefficients
        ideal = self._ideal(rock, load, tool.bit_d_m)
        feed = commands["feed_pressure_pa"]
        return {
            "p_rot_in": rotation_pressure(feed, ideal, rock.fracture_index, c),
            "p_damp": damping_pressure(feed, ideal, c),
        }
