"""Control variable generation: operator variation and collaring (docs/v0/PHYSICS.md §5.3, §5.5)."""

from __future__ import annotations

import numpy as np
from scipy.signal import lfilter

from mwd_sim.config import EffectsConfig
from mwd_sim.rigs.base import Rig

# Fixed draw order, so that an operator's factors do not depend on the rig kind.
_ALL_CONTROLS = ("feed_force_n", "rot_speed_rad_s", "percussion_pressure_pa", "feed_pressure_pa")


def ou_deviation(
    n: int, dz_m: float, theta_per_m: float, sigma: float, rng: np.random.Generator
) -> np.ndarray:
    """Zero-mean Ornstein-Uhlenbeck path sampled every ``dz_m`` (eq. E2).

    ``x[k+1] = x[k] - theta * x[k] * dz + sigma * sqrt(dz) * xi`` with the first value
    drawn from the stationary distribution, so the path has no start-up transient.
    """
    a = 1.0 - theta_per_m * dz_m
    if not abs(a) < 1.0:
        raise ValueError(
            f"control_variation.theta_per_m * dz_sim_m must be between 0 and 2, got "
            f"{theta_per_m * dz_m}"
        )
    step_std = sigma * np.sqrt(dz_m)
    shocks = step_std * rng.standard_normal(n)
    shocks[0] = shocks[0] / np.sqrt(1.0 - a * a)
    return lfilter([1.0], [1.0, -a], shocks)


def collar_ramp(depth_m: np.ndarray, length_m: float, start_fraction: float) -> np.ndarray:
    """Collaring factor: ``start_fraction`` at the collar, rising linearly to 1 at ``length_m``."""
    ramp = start_fraction + (1.0 - start_fraction) * np.asarray(depth_m, dtype=float) / length_m
    return np.minimum(ramp, 1.0)


def draw_operator_factors(operator_cv: float, rng: np.random.Generator) -> dict[str, float]:
    """Per-operator multiplier of each control setpoint (lognormal around 1)."""
    draws = rng.standard_normal(len(_ALL_CONTROLS))
    return {
        name: float(np.exp(operator_cv * z)) for name, z in zip(_ALL_CONTROLS, draws, strict=True)
    }


def generate_controls(
    rig: Rig,
    depth_m: np.ndarray,
    dz_m: float,
    effects: EffectsConfig,
    rng: np.random.Generator,
    operator_factors: dict[str, float] | None = None,
) -> dict[str, np.ndarray]:
    """Control variables along one hole in SI units.

    With every effect off the controls equal the rig setpoints. Operator variation
    (eq. E2) fluctuates around ``setpoint * operator factor``; collaring scales the
    result from ``start_fraction`` to 1 over the collar length.
    """
    n = len(depth_m)
    variation, collar = effects.control_variation, effects.collar
    ramp = (
        collar_ramp(depth_m, collar.length_m, collar.start_fraction)
        if collar.enabled
        else np.ones(n)
    )
    controls: dict[str, np.ndarray] = {}
    for name in rig.control_names:
        setpoint = rig.setpoints[name]
        values = np.full(n, setpoint)
        if variation.enabled:
            factor = 1.0 if operator_factors is None else operator_factors.get(name, 1.0)
            deviation = ou_deviation(
                n, dz_m, variation.theta_per_m, variation.sigma_frac * setpoint, rng
            )
            values = np.maximum(setpoint * factor + deviation, 0.05 * setpoint)
        controls[name] = values * ramp
    return controls
