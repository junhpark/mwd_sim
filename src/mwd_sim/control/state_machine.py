"""Operating states of a hole and their transitions (docs/PHASE3.md, work item 6).

Every condition is judged from sensor values and from values inside the controller:
the measured feed pressure, rotation pressure and rpm, the depth ``bottom_m`` of the
logger and the saturation of the control loops. The true bit force, the true hole
bottom and the rock are not read.

- POSITION -> APPROACH: start of the hole.
- APPROACH -> COLLAR: measured feed pressure above the contact threshold.
- COLLAR -> DRILL: ``bottom_m`` past the collar length.
- DRILL <-> LIMIT: a control output or a drive limit saturated for the entry time /
  free for the return time.
- DRILL, LIMIT -> ANTI_JAM: rpm below a share of its command and the rotation pressure
  high for the entry time.
- ANTI_JAM -> DRILL: the feed is released; rpm above the return share for the settle
  time. Too many jams without progress, or no recovery in time: FAULT.
- DRILL -> ROD_CHANGE -> DRILL: ``bottom_m`` at the next connection depth / after the
  connection time, back through a ramp.
- DRILL -> END: ``bottom_m`` at the planned length.
- DRILL, LIMIT, COLLAR -> FLUSH_ONLY / STOP -> DRILL: a command of the operator
  (:meth:`StateMachine.request`), for its duration, back through a ramp. The command
  ``abort`` ends the hole.
- DRILL, LIMIT, COLLAR -> POSITION -> REENTRY -> DRILL: the command ``reenter``. The
  bit is pulled back until the depth sensor reads the collar, the pass number goes up,
  and the bit runs in again; measured feed pressure above the contact threshold ends
  the re-entry.

The thresholds and durations are generic simulation coefficients
(``equipment/assumed_defaults.yaml``, section ``control``), not the protection settings
of any real rig.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from math import inf

from mwd_sim.data import load_table

# Operating states (data/states.csv). The index is what the loop and the tables use.
STATES: tuple[str, ...] = tuple(row["state"] for row in load_table("states"))
NEW_DEPTH_STATES: frozenset[str] = frozenset(
    row["state"] for row in load_table("states") if row["new_depth"] == "yes"
)
(
    POSITION,
    APPROACH,
    COLLAR,
    DRILL,
    LIMIT,
    ANTI_JAM,
    ROD_CHANGE,
    REENTRY,
    REAM,
    FLUSH_ONLY,
    STOP,
    FAULT,
    END,
) = range(len(STATES))
NEW_DEPTH: tuple[bool, ...] = tuple(name in NEW_DEPTH_STATES for name in STATES)

# How a hole ends, by its last state.
END_STATE = {"planned_depth": END, "stopped": STOP, "fault": FAULT, "data_loss": FAULT}


def _periods(time_s: float, dt_s: float) -> int:
    return max(1, round(time_s / dt_s))


class StateMachine:
    """State of the controller of one hole. :meth:`update` runs once per controller
    period with the measured values of that moment.

    ``on_open(kind)`` and ``on_close(kind, result)`` are called when an event of the
    controller starts and ends; ``on_end(reason)`` when the hole ends.
    """

    def __init__(
        self,
        tuning: Mapping[str, float],
        dt_s: float,
        *,
        length_m: float,
        resolution_m: float,
        collar_m: float = 0.0,
        first_rod_m: float | None = None,
        rod_m: float | None = None,
        rod_change_s: float | None = None,
        dp_rot_limit_pa: float = inf,
        torque_per_pa: float = 0.0,
        power_limit_w: float = inf,
        feed_speed_max_m_s: float = inf,
        on_open: Callable[[str], None] | None = None,
        on_close: Callable[[str, str], None] | None = None,
        on_end: Callable[[str], None] | None = None,
    ) -> None:
        t = tuning
        self.dt_s = dt_s
        self.length_m = length_m
        self.half_res_m = 0.5 * resolution_m
        self.collar_m = collar_m
        self.rod_m = rod_m
        self.next_joint_m = (
            inf if rod_m is None else (rod_m if first_rod_m is None else first_rod_m)
        )
        self.rod_change_n = None if rod_change_s is None else _periods(rod_change_s, dt_s)
        self.dp_rot_limit_pa = dp_rot_limit_pa
        self.torque_per_pa = torque_per_pa
        self.power_limit_w = power_limit_w
        self.feed_speed_max_m_s = feed_speed_max_m_s
        self._open_hook = on_open or (lambda kind: None)
        self._close_hook = on_close or (lambda kind, result: None)
        self._events: set[str] = set()  # events that are open
        self._on_end = on_end or (lambda reason: None)

        self.contact_fraction = t["contact_pressure_fraction"]
        self.limit_fraction = t["limit_fraction"]
        self.limit_enter_n = _periods(t["limit_enter_s"], dt_s)
        self.limit_exit_n = _periods(t["limit_exit_s"], dt_s)
        self.jam_rpm_fraction = t["jam_rpm_fraction"]
        self.jam_pressure_fraction = t["jam_pressure_fraction"]
        self.jam_enter_n = _periods(t["jam_enter_s"], dt_s)
        self.jam_exit_fraction = t["jam_exit_rpm_fraction"]
        self.jam_settle_n = _periods(t["jam_settle_s"], dt_s)
        self.jam_timeout_n = _periods(t["jam_timeout_s"], dt_s)
        self.jam_feed_factor = t["jam_feed_factor"]
        self.jam_recover = t["jam_recover_per_s"] * dt_s
        self.jam_progress_m = t["jam_progress_m"]
        self.jam_max_attempts = round(t["jam_max_attempts"])
        self.ramp_start = t["ramp_start_fraction"]
        self.ramp_step = (1.0 - self.ramp_start) / _periods(t["ramp_s"], dt_s)

        self.state = APPROACH
        self.rod_count = 1
        self.ended = False
        self.end_reason = ""
        self.ramp = 1.0  # share of the commands while they come back after a pause
        self.feed_scale = 1.0  # share of the feed command left by the anti-jamming
        self.limit_cause = ""
        self._count = 0  # periods in which the condition of the next transition held
        self._timer = 0  # periods left of a pause
        self._settle = 0
        self._jam = 0  # periods in which the rotation looked jammed
        self._attempts = 0
        self._jam_bottom_m = -inf
        self._pause = ""  # kind of the pause that the operator asked for
        self.retracting = False  # the bit is being pulled back to the collar
        self.pass_id = 1
        self.fault_cause = "anti_jam_failed"

    # ------------------------------------------------------------------ outputs

    @property
    def driving(self) -> bool:
        """The feed drives (the physics solves the contact)."""
        return self.state in (APPROACH, COLLAR, DRILL, LIMIT, REENTRY)

    @property
    def rotating(self) -> bool:
        """The rotation is on."""
        return self.retracting or self.state in (
            APPROACH,
            COLLAR,
            DRILL,
            LIMIT,
            ANTI_JAM,
            FLUSH_ONLY,
            REENTRY,
        )

    @property
    def regulating(self) -> bool:
        """The control loops are closed: steady drilling, not a ramp."""
        return self.state in (DRILL, LIMIT) and self.ramp >= 1.0

    # -------------------------------------------------------------- transitions

    def _on_open(self, kind: str) -> None:
        self._events.add(kind)
        self._open_hook(kind)

    def _on_close(self, kind: str, result: str) -> None:
        if kind in self._events:
            self._events.discard(kind)
            self._close_hook(kind, result)

    def finish(self, reason: str) -> None:
        """End the hole (planned depth, stop, fault)."""
        if self.ended:
            return
        self._on_close("limit", self.limit_cause)
        for kind in ("collar", "anti_jam", "rod_change", "flush_only", "stop", "reentry"):
            self._on_close(kind, "")
        self.retracting = False
        self.state = END_STATE[reason]
        self.ended = True
        self.end_reason = reason
        self._on_end(reason)

    def abort(self, reason: str) -> bool:
        """The operator ends the hole, whatever it is doing (a command by time,
        docs/PHASE4.md design 5). Returns False if the hole has ended already."""
        if self.ended:
            return False
        self.fault_cause = "operator" if reason == "fault" else reason
        self.finish(reason)
        return True

    def request(self, kind: str, duration_s: float = 0.0, reason: str = "") -> bool:
        """A command of the operator: the operating script and, later, manual control.

        ``flush_only`` keeps rotation and flushing on with feed and percussion off;
        ``stop`` switches everything off; both last ``duration_s`` and return through a
        ramp. ``reenter`` pulls the bit back to the collar and runs it in again as the
        next pass. ``abort`` ends the hole with ``reason``. Returns False if the hole
        is not drilling and the command is not taken.
        """
        if self.ended or self.state not in (COLLAR, DRILL, LIMIT):
            return False
        if kind == "abort":
            self.abort(reason)
            return True
        if kind not in ("flush_only", "stop", "reenter"):
            raise ValueError(f"unknown command '{kind}'")
        self._on_close("limit", self.limit_cause)
        self._on_close("collar", "")
        if kind == "reenter":
            self.state = POSITION
            self.retracting = True
            self._on_open("reentry")
            return True
        self.state = FLUSH_ONLY if kind == "flush_only" else STOP
        self._pause = kind
        self._timer = _periods(duration_s, self.dt_s)
        self._on_open(kind)
        return True

    def _resume(self) -> None:
        """Back to drilling after a pause: the commands come back through a ramp."""
        self.state = DRILL
        self.ramp = self.ramp_start
        self._count = 0

    def update(
        self,
        bottom_m: float,
        p_feed_pa: float,
        p_feed_cmd_pa: float,
        dp_rot_pa: float,
        omega_rad_s: float,
        omega_cmd_rad_s: float,
        rop_m_s: float,
        output_saturated: bool,
        bit_md_m: float = 0.0,
    ) -> None:
        """One controller period. ``bit_md_m`` is the reading of the depth sensor."""
        if self.ended:
            return
        state = self.state
        if state == APPROACH:
            if p_feed_cmd_pa > 0.0 and p_feed_pa > self.contact_fraction * p_feed_cmd_pa:
                if self.collar_m > 0.0:
                    state = self.state = COLLAR
                    self._on_open("collar")
                else:
                    state = self.state = DRILL
            else:
                return
        elif state == POSITION:
            if self.retracting and bit_md_m <= 0.0:  # at the collar: the next pass starts
                self.retracting = False
                self.pass_id += 1
                self.state = REENTRY
            return
        elif state == REENTRY:
            if p_feed_cmd_pa > 0.0 and p_feed_pa > self.contact_fraction * p_feed_cmd_pa:
                state = self.state = DRILL
                self._count = 0
                self._on_close("reentry", "done")
            else:
                return
        if state == COLLAR and bottom_m >= self.collar_m:
            state = self.state = DRILL
            self._count = 0
            self._on_close("collar", "")

        if state in (COLLAR, DRILL, LIMIT):
            if bottom_m >= self.length_m - self.half_res_m:
                self.finish("planned_depth")
                return
            if bottom_m >= self.next_joint_m - self.half_res_m:
                self._on_close("limit", self.limit_cause)
                if self.rod_change_n is None:  # connections take no time
                    self._add_rod()
                    if state == LIMIT:
                        self.state = DRILL
                        self._count = 0
                else:
                    self._on_close("collar", "")
                    self.state = ROD_CHANGE
                    self._timer = self.rod_change_n
                    self._on_open("rod_change")
                return
            if self.ramp < 1.0:
                self.ramp = min(1.0, self.ramp + self.ramp_step)
            elif self.feed_scale < 1.0:
                self.feed_scale = min(1.0, self.feed_scale + self.jam_recover)
            if state == COLLAR:
                return
            self._drill(
                bottom_m, dp_rot_pa, omega_rad_s, omega_cmd_rad_s, rop_m_s, output_saturated
            )
        elif state == ROD_CHANGE:
            self._timer -= 1
            if self._timer <= 0:
                self._add_rod()
                self._on_close("rod_change", "rod_added")
                self._resume()
        elif state in (FLUSH_ONLY, STOP):
            self._timer -= 1
            if self._timer <= 0:
                self._on_close(self._pause, "done")
                self._resume()
        elif state == ANTI_JAM:
            self._timer -= 1
            if omega_rad_s >= self.jam_exit_fraction * omega_cmd_rad_s:
                self._settle += 1
                if self._settle >= self.jam_settle_n:
                    self._on_close("anti_jam", "released")
                    self._resume()
                    return
            else:
                self._settle = 0
            if self._timer <= 0:
                self._on_close("anti_jam", "no_recovery")
                self.finish("fault")

    def _add_rod(self) -> None:
        self.rod_count += 1
        assert self.rod_m is not None
        self.next_joint_m += self.rod_m

    def _drill(
        self,
        bottom_m: float,
        dp_rot_pa: float,
        omega_rad_s: float,
        omega_cmd_rad_s: float,
        rop_m_s: float,
        output_saturated: bool,
    ) -> None:
        """DRILL and LIMIT: jamming first, then the limits."""
        limit = self.dp_rot_limit_pa
        if (
            omega_rad_s < self.jam_rpm_fraction * omega_cmd_rad_s
            and dp_rot_pa >= self.jam_pressure_fraction * limit
        ):
            self._jam += 1
            if self._jam >= self.jam_enter_n:
                self._jam = 0
                self._on_close("limit", self.limit_cause)
                if bottom_m - self._jam_bottom_m < self.jam_progress_m:
                    self._attempts += 1
                else:
                    self._attempts = 1
                self._jam_bottom_m = bottom_m
                self._on_open("anti_jam")
                if self._attempts > self.jam_max_attempts:
                    self._on_close("anti_jam", "failed")
                    self.finish("fault")
                    return
                self.feed_scale *= self.jam_feed_factor
                self.state = ANTI_JAM
                self._timer = self.jam_timeout_n
                self._settle = 0
                return
        else:
            self._jam = 0

        fraction = self.limit_fraction
        cause = ""
        if dp_rot_pa >= fraction * limit:
            cause = "torque"
        elif dp_rot_pa * self.torque_per_pa * omega_rad_s >= fraction * self.power_limit_w:
            cause = "rot_power"
        elif rop_m_s >= fraction * self.feed_speed_max_m_s:
            cause = "feed_speed"
        elif output_saturated:
            cause = "control_output"
        if self.state == DRILL:
            if cause:
                self._count += 1
                if self._count >= self.limit_enter_n:
                    self.state = LIMIT
                    self.limit_cause = cause
                    self._count = 0
                    self._on_open("limit")
            else:
                self._count = 0
        else:  # LIMIT
            if cause:
                self._count = 0
            else:
                self._count += 1
                if self._count >= self.limit_exit_n:
                    self.state = DRILL
                    self._count = 0
                    self._on_close("limit", self.limit_cause)
