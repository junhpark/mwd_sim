"""Control modes as two loops: the feed side and the rotation side (docs/PHASE3.md,
work item 6; docs/PHYSICS.md §11.1).

- ``const_feed_force``: feed supply pressure command fixed; flow command fixed.
- ``const_rop``: PI on the measured rate. Its output is the feed supply pressure
  (rotary) or the percussion pressure (percussive); flow command fixed.
- ``const_rpm``: feed supply pressure command fixed; PI on the measured rpm, its output
  is the flow command.
- ``rot_pressure_feed``: lowers the feed supply pressure by what the rotation pressure
  is above its reference and never raises it; flow command fixed.

The controller reads measured values only. Its gains are given relative to the
feed-forward command and to the target (``K_p = k_p·u_ff / target``), so that one set of
coefficients serves every size of rig. They are generic simulation coefficients, not
the control algorithm of any real rig.
"""

from __future__ import annotations

from collections.abc import Mapping
from math import inf

from mwd_sim.control.pi import PiLoop

MODES: tuple[str, ...] = ("const_feed_force", "const_rop", "const_rpm", "rot_pressure_feed")


class ModeController:
    """Commands of the three drives from their feed-forward values and the measured
    rate, speed and rotation pressure.

    ``feed_pa``, ``omega_rad_s`` and ``perc_pa`` are the outputs. ``saturated`` is set
    while a loop is held at a bound of its output.
    """

    def __init__(
        self,
        mode: str,
        percussive: bool,
        tuning: Mapping[str, float],
        dt_s: float,
        *,
        rop_target_m_s: float | None = None,
        rot_pressure_ref_pa: float | None = None,
        feed_max_pa: float = inf,
        perc_max_pa: float = inf,
        omega_max_rad_s: float = inf,
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown control mode '{mode}'; valid: {list(MODES)}")
        self.percussive = percussive
        self.dt_s = dt_s
        self.t = dict(tuning)
        self.rop_target_m_s = rop_target_m_s
        self.rot_pressure_ref_pa = rot_pressure_ref_pa
        self.feed_max_pa = feed_max_pa
        self.perc_max_pa = perc_max_pa
        self.omega_max_rad_s = omega_max_rad_s
        kaw = self.t["antiwindup_per_s"]
        self._feed = PiLoop(kaw, dt_s)
        self._perc = PiLoop(kaw, dt_s)
        self._omega = PiLoop(kaw, dt_s)
        self.feed_pa = self.omega_rad_s = self.perc_pa = 0.0
        self.saturated = False
        self._started = False
        self._active = False
        self.mode = ""
        self.switch(mode)

    def switch(self, mode: str) -> None:
        """Change the mode. The loops that take over start from the outputs as they
        are, so the commands do not jump."""
        if mode not in MODES:
            raise ValueError(f"unknown control mode '{mode}'; valid: {list(MODES)}")
        if mode == "const_rop" and self.rop_target_m_s is None:
            raise ValueError("mode 'const_rop' needs a target rate")
        if mode == "rot_pressure_feed" and self.rot_pressure_ref_pa is None:
            raise ValueError("mode 'rot_pressure_feed' needs a reference rotation pressure")
        self.mode = mode
        self._active = False  # the next active update resets the integrators

    def _slew(self, last: float, target: float, u_ff: float) -> float:
        """Rate limit of an output that no loop drives."""
        step = self.t["output_rate_per_s"] * abs(u_ff) * self.dt_s
        if target > last + step:
            return last + step
        if target < last - step:
            return last - step
        return target

    def update(
        self,
        feed_ff_pa: float,
        omega_ff_rad_s: float,
        perc_ff_pa: float,
        rop_m_s: float,
        omega_meas_rad_s: float,
        dp_rot_pa: float,
        active: bool,
    ) -> None:
        """One controller period. While ``active`` is False (collaring, a pause, a
        ramp) the loops rest and the outputs keep their ratio to the feed-forward."""
        t, mode = self.t, self.mode
        if not self._started:
            # First call: the drives start at their commands.
            self.feed_pa, self.omega_rad_s, self.perc_pa = feed_ff_pa, omega_ff_rad_s, perc_ff_pa
            self._ff = (feed_ff_pa, omega_ff_rad_s, perc_ff_pa)
            self._started = True
        last_feed_ff, last_omega_ff, last_perc_ff = self._ff
        self._ff = (feed_ff_pa, omega_ff_rad_s, perc_ff_pa)
        if not active:
            # Follow the feed-forward in the ratio that the outputs had to it.
            if last_feed_ff > 0.0:
                self.feed_pa *= feed_ff_pa / last_feed_ff
            if last_omega_ff > 0.0:
                self.omega_rad_s *= omega_ff_rad_s / last_omega_ff
            if last_perc_ff > 0.0:
                self.perc_pa *= perc_ff_pa / last_perc_ff
            self._active = False
            self.saturated = False
            return

        rate = t["output_rate_per_s"] * self.dt_s
        low_f, high_f = t["output_min_fraction"], t["output_max_fraction"]
        start = not self._active
        self._active = True
        saturated = False

        # Feed side.
        feed_loop = perc_loop = False
        if mode == "const_rop":
            target = self.rop_target_m_s
            assert target is not None
            if self.percussive:
                perc_loop = True
                u_ff, loop, top = perc_ff_pa, self._perc, self.perc_max_pa
            else:
                feed_loop = True
                u_ff, loop, top = feed_ff_pa, self._feed, self.feed_max_pa
            scale = u_ff / target
            kp, ki = t["rop_kp"] * scale, t["rop_ki_per_s"] * scale
            high = top if top < inf else high_f * u_ff
            if start:
                last = self.perc_pa if self.percussive else self.feed_pa
                loop.reset(last, target, rop_m_s, u_ff, kp, low_f * u_ff, high)
            out = loop.update(target, rop_m_s, u_ff, kp, ki, low_f * u_ff, high, rate * u_ff)
            saturated = loop.side != 0
            if self.percussive:
                self.perc_pa = out
            else:
                self.feed_pa = out
        elif mode == "rot_pressure_feed":
            feed_loop = True
            target = self.rot_pressure_ref_pa
            assert target is not None
            scale = feed_ff_pa / target
            kp, ki = t["rot_pressure_kp"] * scale, t["rot_pressure_ki_per_s"] * scale
            loop = self._feed
            # The top of the output is the feed-forward itself: the loop never raises it.
            low, step = low_f * feed_ff_pa, rate * feed_ff_pa
            if start:
                loop.reset(self.feed_pa, target, dp_rot_pa, feed_ff_pa, kp, low, feed_ff_pa)
            self.feed_pa = loop.update(target, dp_rot_pa, feed_ff_pa, kp, ki, low, feed_ff_pa, step)
            saturated = loop.side < 0
        if not feed_loop:
            self.feed_pa = self._slew(self.feed_pa, feed_ff_pa, feed_ff_pa)
        if not perc_loop:
            self.perc_pa = self._slew(self.perc_pa, perc_ff_pa, perc_ff_pa)

        # Rotation side.
        if mode == "const_rpm":
            loop = self._omega
            kp, ki = t["rpm_kp"], t["rpm_ki_per_s"]
            high = min(self.omega_max_rad_s, high_f * omega_ff_rad_s)
            if start:
                loop.reset(
                    self.omega_rad_s,
                    omega_ff_rad_s,
                    omega_meas_rad_s,
                    omega_ff_rad_s,
                    kp,
                    low_f * omega_ff_rad_s,
                    high,
                )
            self.omega_rad_s = loop.update(
                omega_ff_rad_s,
                omega_meas_rad_s,
                omega_ff_rad_s,
                kp,
                ki,
                low_f * omega_ff_rad_s,
                high,
                rate * omega_ff_rad_s,
            )
            saturated = saturated or loop.side != 0
        else:
            self.omega_rad_s = self._slew(self.omega_rad_s, omega_ff_rad_s, omega_ff_rad_s)
        self.saturated = saturated
