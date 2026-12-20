"""Percussive (top-hammer, DTH) drilling model, eqs. P1-P5 of docs/v0/PHYSICS.md §4."""

from __future__ import annotations

import numpy as np

from mwd_sim import units
from mwd_sim.config import PERCUSSIVE_CHANNELS, PercussiveRigConfig
from mwd_sim.geology.grid import RockSamples
from mwd_sim.rigs.base import PR_KEY, Channel

_TO_BAR = 1.0 / units.PA_PER_BAR


class PercussiveRig:
    kind = "percussive"
    control_names = ("percussion_pressure_pa", "feed_pressure_pa")
    channel_names = PERCUSSIVE_CHANNELS
    channels = (
        Channel(PR_KEY, "pr_m_per_min", units.S_PER_MIN),
        Channel("percussion_pressure_pa", "percussion_pressure_bar", _TO_BAR),
        Channel("feed_pressure_pa", "feed_pressure_bar", _TO_BAR),
        Channel("rotation_pressure_pa", "rotation_pressure_bar", _TO_BAR),
        Channel("damping_pressure_pa", "damping_pressure_bar", _TO_BAR),
    )
    void_reduced_keys = ("feed_pressure_pa", "rotation_pressure_pa", "damping_pressure_pa")
    fracture_noisy_keys = ("rotation_pressure_pa",)

    def __init__(self, cfg: PercussiveRigConfig) -> None:
        self.id = cfg.id
        self.operator_id = cfg.operator_id
        self.hammer = cfg.hammer
        self.bit_diameter_m = float(units.mm_to_m(cfg.bit_diameter_mm))
        self.bit_area_m2 = np.pi * self.bit_diameter_m**2 / 4.0
        self.drill_rod_length_m = cfg.rod_length_m
        # Rod changes (and joint losses) only apply to top-hammer strings.
        self.rod_length_m = cfg.rod_length_m if cfg.hammer == "top" else None
        self.blow_energy_ref_j = cfg.blow_energy_ref_j
        self.blow_freq_ref_hz = cfg.blow_freq_ref_hz
        self.pressure_ref_pa = float(units.bar_to_pa(cfg.pressure_ref_bar))
        self.efficiency0 = cfg.efficiency0
        self.joint_loss = cfg.joint_loss
        self.feed_ratio_opt = cfg.feed_ratio_opt
        self.feed_match_width = cfg.feed_match_width
        self.k_se = cfg.k_se
        self.rotation_p0_pa = float(units.bar_to_pa(cfg.rotation_p0_bar))
        self.rotation_c_feed = cfg.rotation_c_feed
        self.rotation_c_pr_pa = float(units.bar_to_pa(cfg.rotation_c_pr_bar))
        self.rotation_c_fracture_pa = float(units.bar_to_pa(cfg.rotation_c_fracture_bar))
        self.damping_p0_pa = float(units.bar_to_pa(cfg.damping_p0_bar))
        self.damping_d_feed = cfg.damping_d_feed
        self.damping_d_pr_pa = float(units.bar_to_pa(cfg.damping_d_pr_bar))
        self.pr_ref_m_per_s = float(units.m_per_min_to_m_per_s(cfg.pr_ref_m_per_min))
        self.setpoints = {
            "percussion_pressure_pa": float(units.bar_to_pa(cfg.setpoints.percussion_pressure_bar)),
            "feed_pressure_pa": float(units.bar_to_pa(cfg.setpoints.feed_pressure_bar)),
        }
        self.sensor_gain = dict(cfg.sensor_gain)
        self.max_feed_speed_m_per_s = float(
            units.m_per_min_to_m_per_s(cfg.limits.max_feed_speed_m_per_min)
        )

    def percussion_power(self, percussion_pressure_pa: np.ndarray) -> np.ndarray:
        """Percussion power in W (eq. P1): blow energy times blow frequency."""
        ratio = percussion_pressure_pa / self.pressure_ref_pa
        return (self.blow_energy_ref_j * ratio) * (self.blow_freq_ref_hz * np.sqrt(ratio))

    def efficiency(
        self, depth_m: np.ndarray, percussion_pressure_pa: np.ndarray, feed_pressure_pa: np.ndarray
    ) -> np.ndarray:
        """Energy transfer efficiency (eq. P2): rod joints and feed/percussion matching."""
        if self.hammer == "top":
            n_joint = np.floor(np.asarray(depth_m, dtype=float) / self.drill_rod_length_m)
        else:
            n_joint = np.zeros(np.shape(depth_m))
        r = feed_pressure_pa / (self.feed_ratio_opt * percussion_pressure_pa)
        match = np.exp(-np.square(np.log(r)) / (2.0 * self.feed_match_width**2))
        return self.efficiency0 * (1.0 - self.joint_loss) ** n_joint * match

    def response(self, rock: RockSamples, controls: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
        """Ideal response in SI units (eqs. P1-P5), before wear, limits and noise."""
        ucs_pa = np.asarray(rock.ucs_pa, dtype=float)
        p_perc = np.broadcast_to(
            np.asarray(controls["percussion_pressure_pa"], dtype=float), ucs_pa.shape
        )
        p_feed = np.broadcast_to(
            np.asarray(controls["feed_pressure_pa"], dtype=float), ucs_pa.shape
        )
        delivered_w = self.efficiency(rock.depth_m, p_perc, p_feed) * self.percussion_power(p_perc)
        pr = delivered_w / (self.bit_area_m2 * self.k_se * ucs_pa)  # eq. P3
        pr_rel = pr / self.pr_ref_m_per_s
        rotation = (
            self.rotation_p0_pa
            + self.rotation_c_feed * p_feed
            + self.rotation_c_pr_pa * pr_rel
            + self.rotation_c_fracture_pa * np.asarray(rock.fracture_index, dtype=float)
        )  # eq. P4
        damping = np.maximum(
            self.damping_p0_pa + self.damping_d_feed * p_feed - self.damping_d_pr_pa * pr_rel, 0.0
        )  # eq. P5
        return {
            PR_KEY: pr,
            "percussion_pressure_pa": p_perc.copy(),
            "feed_pressure_pa": p_feed.copy(),
            "rotation_pressure_pa": rotation,
            "damping_pressure_pa": damping,
        }

    def limit_controls(
        self, rock: RockSamples, controls: dict[str, np.ndarray]
    ) -> dict[str, np.ndarray]:
        """Percussive rigs have no control-reducing limit; only the feed speed cap applies."""
        return controls

    def specific_energy_pa(self, rock: RockSamples, response: dict[str, np.ndarray]) -> np.ndarray:
        """Delivered percussion energy per unit volume, in Pa (eqs. P1-P3 rearranged).

        NaN where the bit does not advance.
        """
        pr = np.asarray(response[PR_KEY], dtype=float)
        p_perc = response["percussion_pressure_pa"]
        delivered_w = self.efficiency(
            rock.depth_m, p_perc, response["feed_pressure_pa"]
        ) * self.percussion_power(p_perc)
        with np.errstate(divide="ignore", invalid="ignore"):
            se = delivered_w / (self.bit_area_m2 * pr)
        return np.where(pr > 0, se, np.nan)
