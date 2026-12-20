"""Command generation: operator variation and collaring (docs/v0/PHYSICS.md §5.3, §5.5)."""

from __future__ import annotations

import numpy as np
from scipy.signal import lfilter

from mwd_sim.config import EffectsConfig

# Fixed draw order, so that an operator's factors do not depend on the method.
_ALL_CONTROLS = ("feed_force_n", "rot_speed_rad_s", "percussion_pressure_pa", "feed_pressure_pa")


def control_names(method: str, setpoints: dict[str, float]) -> tuple[str, ...]:
    """Commands of one configuration in the order in which their variation is drawn.

    Rotary: feed, rotation speed. Percussive: percussion pressure, feed and, when it
    is set, rotation speed. The feed is a force or a supply pressure, whichever the
    configuration gives. The order is that of Phase 1, which keeps its random streams.
    """
    feed = "feed_force_n" if "feed_force_n" in setpoints else "feed_pressure_pa"
    if method == "ROTARY":
        return (feed, "rot_speed_rad_s")
    names: tuple[str, ...] = ("percussion_pressure_pa", feed)
    if "rot_speed_rad_s" in setpoints:
        names += ("rot_speed_rad_s",)
    return names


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
            f"control_variation.theta_per_m * engine.dz_m must be between 0 and 2, got "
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
    """Per-operator multiplier of each setpoint (lognormal around 1)."""
    draws = rng.standard_normal(len(_ALL_CONTROLS))
    return {
        name: float(np.exp(operator_cv * z)) for name, z in zip(_ALL_CONTROLS, draws, strict=True)
    }


def generate_controls(
    setpoints: dict[str, float],
    depth_m: np.ndarray,
    dz_m: float,
    effects: EffectsConfig,
    rng: np.random.Generator,
    operator_factors: dict[str, float] | None = None,
) -> dict[str, np.ndarray]:
    """Commands along one hole in SI units, in the order of ``setpoints``.

    With every effect off the commands equal the setpoints. Operator variation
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
    for name, setpoint in setpoints.items():
        values = np.full(n, setpoint)
        if variation.enabled:
            factor = 1.0 if operator_factors is None else operator_factors.get(name, 1.0)
            deviation = ou_deviation(
                n, dz_m, variation.theta_per_m, variation.sigma_frac * setpoint, rng
            )
            values = np.maximum(setpoint * factor + deviation, 0.05 * setpoint)
        controls[name] = values * ramp
    return controls
