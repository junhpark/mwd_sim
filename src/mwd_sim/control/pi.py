"""PI loop with saturation, rate limit and back-calculation (docs/PHYSICS.md §11.1, eq. K1).

    e = target − measured
    u* = u_ff + K_p·e + I
    u = rate_limit(clip(u*))
    dI/dt = K_i·e + K_aw·(u − u*)

The gains, bounds and durations are generic simulation coefficients; they are not the
settings of any real rig.
"""

from __future__ import annotations

from math import inf


def pi_update(
    integral: float,
    out_last: float,
    target: float,
    measured: float,
    u_ff: float,
    kp: float,
    ki: float,
    kaw: float,
    low: float,
    high: float,
    max_step: float,
    dt_s: float,
) -> tuple[float, float, int]:
    """One period of eq. K1.

    Returns the output, the new integral and the side on which the unlimited output
    ``u*`` left the bounds (-1 below ``low``, 1 above ``high``, 0 inside). ``max_step``
    is the largest change of the output in one period (rate limit × period).
    """
    error = target - measured
    raw = u_ff + kp * error + integral
    out = raw
    side = 0
    if out > high:
        out, side = high, 1
    elif out < low:
        out, side = low, -1
    if out > out_last + max_step:
        out = out_last + max_step
    elif out < out_last - max_step:
        out = out_last - max_step
    integral += dt_s * (ki * error + kaw * (out - raw))
    return out, integral, side


def bumpless_integral(
    out_last: float,
    target: float,
    measured: float,
    u_ff: float,
    kp: float,
    low: float = -inf,
    high: float = inf,
) -> float:
    """Integral with which the next output of eq. K1 equals the last output (used when
    a loop takes over: change of mode, end of a pause).

    If the last output sits on a bound and the proportional term alone already holds
    it there, the integral starts at zero: an integral that only cancels that term
    would pull the output off the bound as soon as the error shrinks.
    """
    integral = out_last - u_ff - kp * (target - measured)
    if (out_last >= high and integral < 0.0) or (out_last <= low and integral > 0.0):
        return 0.0
    return integral


class PiLoop:
    """State of one PI loop: its integral, its last output and where it is limited."""

    __slots__ = ("kaw", "dt_s", "integral", "out", "side")

    def __init__(self, kaw: float, dt_s: float) -> None:
        self.kaw = kaw
        self.dt_s = dt_s
        self.integral = 0.0
        self.out = 0.0
        self.side = 0

    def reset(
        self,
        out: float,
        target: float,
        measured: float,
        u_ff: float,
        kp: float,
        low: float = -inf,
        high: float = inf,
    ) -> None:
        """Start from an output: the next output continues from ``out``."""
        self.integral = bumpless_integral(out, target, measured, u_ff, kp, low, high)
        self.out = out
        self.side = 0

    def update(
        self,
        target: float,
        measured: float,
        u_ff: float,
        kp: float,
        ki: float,
        low: float,
        high: float,
        max_step: float,
    ) -> float:
        self.out, self.integral, self.side = pi_update(
            self.integral,
            self.out,
            target,
            measured,
            u_ff,
            kp,
            ki,
            self.kaw,
            low,
            high,
            max_step,
            self.dt_s,
        )
        return self.out
