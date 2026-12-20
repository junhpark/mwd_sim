"""Rotary (tricone) drilling model, eqs. R1-R4 of docs/v0/PHYSICS.md §3."""

from __future__ import annotations

import numpy as np

from mwd_sim import units
from mwd_sim.config import ROTARY_CHANNELS, RotaryRigConfig
from mwd_sim.geology.grid import RockSamples
from mwd_sim.rigs.base import PR_KEY, Channel

_BISECTION_STEPS = 60


class RotaryRig:
    kind = "rotary"
    control_names = ("feed_force_n", "rot_speed_rad_s")
    channel_names = ROTARY_CHANNELS
    channels = (
        Channel(PR_KEY, "pr_m_per_min", units.S_PER_MIN),
        Channel("feed_force_n", "feed_force_kn", 1.0 / units.N_PER_KN),
        Channel("rot_speed_rad_s", "rpm", units.S_PER_MIN / units.RAD_PER_REV),
        Channel("torque_nm", "torque_nm", 1.0),
        Channel("air_pressure_pa", "air_pressure_bar", 1.0 / units.PA_PER_BAR),
    )
    void_reduced_keys = ("feed_force_n", "torque_nm")
    fracture_noisy_keys = ("torque_nm",)

    def __init__(self, cfg: RotaryRigConfig) -> None:
        self.id = cfg.id
        self.operator_id = cfg.operator_id
        self.bit_diameter_m = float(units.mm_to_m(cfg.bit_diameter_mm))
        self.bit_area_m2 = np.pi * self.bit_diameter_m**2 / 4.0
        self.pr_scale = cfg.pr_scale
        self.torque_c1 = cfg.torque_c1
        self.torque_c2 = cfg.torque_c2
        self.air_pressure0_pa = float(units.bar_to_pa(cfg.air_pressure0_bar))
        # bar per (m/min) -> Pa per (m/s)
        self.air_k_pa_s_per_m = cfg.air_k_bar_per_m_per_min * units.PA_PER_BAR * units.S_PER_MIN
        self.setpoints = {
            "feed_force_n": float(units.kn_to_n(cfg.setpoints.feed_force_kn)),
            "rot_speed_rad_s": float(units.rpm_to_rad_s(cfg.setpoints.rpm)),
        }
        self.sensor_gain = dict(cfg.sensor_gain)
        self.max_feed_speed_m_per_s = float(
            units.m_per_min_to_m_per_s(cfg.limits.max_feed_speed_m_per_min)
        )
        self.torque_max_nm = cfg.limits.torque_max_nm
        self.rod_length_m = cfg.rod_length_m

    def penetration_rate(
        self, ucs_pa: np.ndarray, feed_force_n: np.ndarray, rot_speed_rad_s: np.ndarray
    ) -> np.ndarray:
        """Penetration rate in m/s (eq. R1, Bauer and Calder 1967).

        The strength term is floored at 1.0 and the result scaled by ``pr_scale``.
        """
        strength_term = np.maximum(61.0 - 28.0 * np.log10(units.pa_to_kpsi(ucs_pa)), 1.0)
        weight_per_inch = units.n_to_klbf(feed_force_n) / units.m_to_inch(self.bit_diameter_m)
        pr_ft_per_h = strength_term * weight_per_inch * units.rad_s_to_rpm(rot_speed_rad_s) / 300.0
        return self.pr_scale * units.ft_per_h_to_m_per_s(pr_ft_per_h)

    def torque(
        self, pr_m_per_s: np.ndarray, feed_force_n: np.ndarray, rot_speed_rad_s: np.ndarray
    ) -> np.ndarray:
        """Bit torque in N·m (eq. R2, after Warren 1984)."""
        depth_of_cut_m = pr_m_per_s / units.rad_s_to_rps(rot_speed_rad_s)
        d = self.bit_diameter_m
        return feed_force_n * d * (self.torque_c1 + self.torque_c2 * np.sqrt(depth_of_cut_m / d))

    def air_pressure(self, pr_m_per_s: np.ndarray) -> np.ndarray:
        """Bailing air pressure in Pa (eq. R4)."""
        return self.air_pressure0_pa + self.air_k_pa_s_per_m * pr_m_per_s

    def response(self, rock: RockSamples, controls: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
        """Ideal response in SI units (eqs. R1, R2, R4), before wear, limits and noise."""
        ucs_pa = np.asarray(rock.ucs_pa, dtype=float)
        force = np.broadcast_to(np.asarray(controls["feed_force_n"], dtype=float), ucs_pa.shape)
        speed = np.broadcast_to(np.asarray(controls["rot_speed_rad_s"], dtype=float), ucs_pa.shape)
        pr = self.penetration_rate(ucs_pa, force, speed)
        return {
            PR_KEY: pr,
            "feed_force_n": force.copy(),
            "rot_speed_rad_s": speed.copy(),
            "torque_nm": self.torque(pr, force, speed),
            "air_pressure_pa": self.air_pressure(pr),
        }

    def limit_controls(
        self, rock: RockSamples, controls: dict[str, np.ndarray]
    ) -> dict[str, np.ndarray]:
        """Lower the feed force where torque would exceed ``torque_max_nm`` (§5.4).

        Torque from eqs. R1 and R2 increases monotonically with feed force, so the
        force that gives exactly the torque limit is found by bisection.
        """
        if self.torque_max_nm is None:
            return controls
        ucs_pa = np.asarray(rock.ucs_pa, dtype=float)
        force = np.broadcast_to(np.asarray(controls["feed_force_n"], dtype=float), ucs_pa.shape)
        speed = np.broadcast_to(np.asarray(controls["rot_speed_rad_s"], dtype=float), ucs_pa.shape)

        def torque_at(f: np.ndarray, where: np.ndarray) -> np.ndarray:
            pr = self.penetration_rate(ucs_pa[where], f, speed[where])
            return self.torque(pr, f, speed[where])

        over = torque_at(force, np.ones(ucs_pa.shape, dtype=bool)) > self.torque_max_nm
        if not over.any():
            return controls
        low = np.zeros(int(over.sum()))
        high = force[over].copy()
        for _ in range(_BISECTION_STEPS):
            mid = 0.5 * (low + high)
            too_high = torque_at(mid, over) > self.torque_max_nm
            high = np.where(too_high, mid, high)
            low = np.where(too_high, low, mid)
        limited = force.copy()
        limited[over] = low
        return {**controls, "feed_force_n": limited}

    def specific_energy_pa(self, rock: RockSamples, response: dict[str, np.ndarray]) -> np.ndarray:
        """Specific energy in Pa (eq. R3, Teale 1965); NaN where the bit does not advance."""
        pr = np.asarray(response[PR_KEY], dtype=float)
        area = self.bit_area_m2
        with np.errstate(divide="ignore", invalid="ignore"):
            rotary = response["rot_speed_rad_s"] * response["torque_nm"] / (area * pr)
        return np.where(pr > 0, response["feed_force_n"] / area + rotary, np.nan)
