"""Manual control behind the websocket (docs/PHASE4.md, design 5; docs/PHASE5.md,
design 6).

A :class:`LiveSession` holds one :class:`~mwd_sim.engine.session.ManualSession` and
turns it into messages: what the samples, closed intervals, events and command
outcomes of a stretch of simulated time look like on the wire. It computes nothing of
its own; the numbers come from the engine. Truth (the rock along the hole, the true
hole bottom, where the rock changes) is only in the messages of a session whose
``truth`` is on: it is set when the session is made and by the message ``truth``.
Turning it on or off changes what is sent, never what is drilled.

The websocket route calls :meth:`LiveSession.tick` every 0.1 s of wall time and
:meth:`LiveSession.handle` for every message of the screen.
"""

from __future__ import annotations

import math
import secrets
import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np
from pydantic import ValidationError

from mwd_sim import units
from mwd_sim.api.errors import ApiError
from mwd_sim.config import ABORT_REASONS, CommandConfig, Scenario
from mwd_sim.control.state_machine import STATES
from mwd_sim.engine.run import RunResult
from mwd_sim.engine.session import ManualSession
from mwd_sim.engine.time_domain import HoleRun
from mwd_sim.measurement.logger import IntervalRow
from mwd_sim.report import console, site
from mwd_sim.report.view import grid_field, grid_info, json_list

TICK_S = 0.1  # wall time between two stretches of simulated time
SPEEDS: tuple[float, ...] = (1.0, 5.0, 20.0, 60.0)  # times real time; "max" is one more
MAX_BUDGET_S = 0.06  # wall time that one stretch at "max" may take
MAX_STEP_S = 2.0  # simulated time between two looks at the clock at "max"
MAX_SESSIONS = 4
IDLE_S = 300.0  # a session without a connection is dropped after this long
DEFAULT_DURATION_S = 10.0  # of flush_only and stop, where the screen gives none

# Settings that the operator moves: command field, key of the engine (SI), unit, to SI.
_SETTINGS: tuple[tuple[str, str, str, Callable[[float], float]], ...] = (
    ("feed_pressure_bar", "feed_pressure_pa", "bar", lambda v: float(units.bar_to_pa(v))),
    ("rpm", "omega_rad_s", "rpm", lambda v: float(units.rpm_to_rad_s(v))),
    (
        "percussion_pressure_bar",
        "percussion_pressure_pa",
        "bar",
        lambda v: float(units.bar_to_pa(v)),
    ),
)
MODES = ("const_feed_force", "const_rop", "const_rpm", "rot_pressure_feed")
_MODE_TARGETS = {"const_rop": "rop_m_per_min", "rot_pressure_feed": "rot_pressure_bar"}


def _number(value: Any) -> float | None:
    """A float with six significant digits; a blank is None."""
    if value is None:
        return None
    value = float(value)
    return float(f"{value:.6g}") if math.isfinite(value) else None


def _plain(row: dict[str, Any]) -> dict[str, Any]:
    """A row for JSON: floats cut to six digits, blanks as None."""
    return {
        key: _number(value) if isinstance(value, float | np.floating) else value
        for key, value in row.items()
    }


class LiveSession:
    """One session of manual control and its state on the wire."""

    def __init__(
        self,
        session_id: str,
        cfg: Scenario,
        truth: bool,
        name: str,
        title: str | None = None,
        speed: float = 1.0,
    ) -> None:
        self.session_id = session_id
        self.name = name
        self.title = title  # of the site card that the session was made from
        self.truth = truth
        # The site as the scenario gives it: a session drills a fan as a list of holes.
        self.described = site.describe(cfg)
        self.lock = threading.Lock()
        self.finishing = threading.Lock()  # held while the run is written
        self.session = ManualSession(
            cfg,
            auto_next=False,
            on_sample=self._on_sample,
            on_interval=self._on_interval,
            on_command=self._on_command,
        )
        self.running = False
        self.speed: float | None = speed  # None: as fast as the server computes
        self.run_id: str | None = None
        self.connection = 0  # counts the connections; the newest one owns the session
        self.connected = False
        self.discarded = False  # thrown away without a record: its screen is told so
        self.left_at = time.monotonic()
        self._samples: list[dict[str, Any]] = []
        self._closed: list[IntervalRow] = []
        self._outcomes: list[dict[str, Any]] = []
        self._events_sent = 0
        self._run: HoleRun | None = None  # the hole in progress, or the last one
        self._end_reason: str | None = None
        self._last: dict[str, Any] = {}  # the latest sample
        # What a connection that comes back needs of the hole in progress.
        self.intervals: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.commands: list[dict[str, Any]] = []
        self.taken = 0
        self.dropped = 0
        self._window = {key: (low, high) for key, (low, high) in self.session.limits().items()}
        self._marks: list[dict[str, Any]] = []  # where the rock of the hole changes (truth)
        self._marks_passed = 0
        self._open_hole()
        assert self._run is not None
        channels = [*self._run.channels, "rop_m_s"]  # the rate is a column of its own
        self.console = console.console(self.session.rig, channels)

    # ---------------------------------------------------------------- callbacks

    def _on_sample(self, sample: dict[str, Any]) -> None:
        self._samples.append(sample)

    def _on_interval(self, row: IntervalRow) -> None:
        self._closed.append(row)

    def _on_command(self, entry: dict[str, Any]) -> None:
        self._outcomes.append(entry)

    # -------------------------------------------------------------------- state

    def _open_hole(self) -> bool:
        if self.session.next_hole() is None:
            return False
        self._run = self.session.run
        self._end_reason = None
        self._events_sent = 0
        self._last = {}
        self.intervals, self.events, self.commands = [], [], []
        plan = self._run.plan
        names = tuple(self.session.cfg.geology.unit_names)
        self._marks = site.rock_marks(plan.dz_m, plan.rock.unit_id, plan.rock.is_void, names)
        self._marks_passed = 0
        return True

    @property
    def hole_open(self) -> bool:
        return self.session.run is not None

    def _display(self, values: dict[str, Any]) -> dict[str, float | None]:
        """Settings of the engine (SI) in the units of the commands."""
        out: dict[str, float | None] = {}
        for field, key, _, to_si in _SETTINGS:
            if key in self._window:
                value = values.get(key)
                out[field] = None if value is None else _number(value / to_si(1.0))
        return out

    def setting_list(self) -> list[dict[str, Any]]:
        """The settings of this configuration with their operating limits."""
        out = []
        for field, key, unit, to_si in _SETTINGS:
            if key not in self._window:
                continue
            low, high = self._window[key]
            out.append(
                {
                    "name": field,
                    "unit": unit,
                    "low": _number(low / to_si(1.0)),
                    "high": _number(high / to_si(1.0)),  # None: no upper limit
                }
            )
        return out

    def hole_message(self) -> dict[str, Any]:
        """The hole in progress (or the last one). With truth on: the rock along it."""
        run = self._run
        assert run is not None
        hole = run.hole
        message: dict[str, Any] = {
            "type": "hole",
            "hole_id": hole.hole_id,
            "index": self.session.holes.index(hole),
            "length_m": _number(run.plan.length_m),
            "collar_m": [_number(v) for v in hole.collar_m],
            "theta_deg": _number(hole.theta_deg),
            "az_deg": _number(hole.az_deg),
        }
        if self.truth:
            rock = run.plan.rock
            message["truth"] = {
                "md_m": json_list(rock.md_m, rounded=True),
                "unit_id": json_list(rock.unit_id),
                "is_void": json_list(np.asarray(rock.is_void, dtype=bool)),
                "units": list(self.session.cfg.geology.unit_names),
                "marks": self._marks,
            }
        return message

    def _passed_marks(self) -> list[dict[str, Any]]:
        """The changes of the rock that the hole bottom has passed since the last
        call. They are counted with truth off as well, so that turning it on does not
        bring up old ones."""
        run = self._run
        assert run is not None
        bottom = run.bottom_true_m
        first = self._marks_passed
        while self._marks_passed < len(self._marks) and (
            self._marks[self._marks_passed]["md_m"] <= bottom
        ):
            self._marks_passed += 1
        return self._marks[first : self._marks_passed]

    def geology(self) -> dict[str, Any]:
        """The rock grid of the session (truth)."""
        self._need_truth()
        cfg = self.session.cfg
        features = cfg.geology.model_dump(mode="json", by_alias=True).get("features") or []
        return grid_info(self.session.grid, features)

    def geology_field(self, name: str) -> bytes:
        """One field of the rock grid of the session as raw bytes (truth)."""
        self._need_truth()
        return grid_field(self.session.grid, name)

    def _need_truth(self) -> None:
        if not self.truth:
            raise ApiError(403, "truth_off", "the rock is shown only while rock view is on")

    def status(self) -> dict[str, Any]:
        run = self._run
        assert run is not None
        session = self.session
        last = self._last
        message: dict[str, Any] = {
            "type": "status",
            "running": self.running,
            "speed": "max" if self.speed is None else self.speed,
            "hole_id": run.hole.hole_id,
            "hole_open": self.hole_open,
            "end_reason": self._end_reason,
            "holes_done": session.holes_done,
            "holes_total": len(session.holes),
            "remaining": session.remaining,
            "state": STATES[run.state],
            "t_s": _number(run.hole_time_s),
            "md_m": _number(last.get("md_m")),
            "bottom_m": _number(last.get("bottom_m", 0.0)),
            "rod_count": int(run.rod_count),  # the logger's channel, as in the time log
            "mode": run.settings["mode"],
            "settings": self._display(run.settings),
            "planned": self._display(run.planned_settings),
            "open_events": [_plain(event) for event in run.open_events],
            "commands": {"taken": self.taken, "dropped": self.dropped},
        }
        if self.truth:
            message["truth"] = {"bottom_true_m": _number(run.bottom_true_m)}
        return message

    def hello(self) -> dict[str, Any]:
        """What a screen needs when it connects (also when it comes back)."""
        session = self.session
        rig = session.rig
        run = self._run
        assert run is not None
        return {
            "type": "hello",
            "session_id": self.session_id,
            "name": self.name,
            "title": self.title,
            "truth": self.truth,
            "site": self.described["site"],
            "rig": self.described["rig"],
            "gauges": self.console["gauges"],
            "warning_states": self.console["warning_states"],
            "warning_events": self.console["warning_events"],
            "config_id": rig.config_id,
            "method": rig.method,
            "channels": list(run.channels),
            "sample_hz": _number(rig.logger.time_rate_hz),
            "settings": self.setting_list(),
            "modes": list(MODES),
            "mode_targets": dict(_MODE_TARGETS),
            "speeds": [*SPEEDS, "max"],
            "abort_reasons": list(ABORT_REASONS),
            "holes": [
                {"hole_id": hole.hole_id, "length_m": _number(hole.length_m)}
                for hole in session.holes
            ],
            "hole": self.hole_message(),
            "status": self.status(),
            "intervals": self.intervals,
            "events": self.events,
            "commands": self.commands,
        }

    # ------------------------------------------------------------------ messages

    def _drain(self) -> list[dict[str, Any]]:
        """Messages for what the engine has put out since the last call."""
        run = self._run
        assert run is not None
        out: list[dict[str, Any]] = []
        samples, self._samples = self._samples, []
        if samples:
            self._last = samples[-1]
            columns = {
                key: json_list([sample[key] for sample in samples], rounded=True)
                for key in ("t_s", "md_m", "bottom_m", "rop_m_s")
            }
            out.append(
                {
                    "type": "samples",
                    "hole_id": run.hole.hole_id,
                    **columns,
                    "state": [sample["state"] for sample in samples],
                    "quality": [int(sample["quality"]) for sample in samples],
                    "values": {
                        name: json_list([sample[name] for sample in samples], rounded=True)
                        for name in run.channels
                    },
                }
            )
        closed, self._closed = self._closed, []
        for row in closed:
            interval = _plain(run.interval_values(row))
            self.intervals.append(interval)
            out.append({"type": "interval", "interval": interval})
        events = run.events
        for event in events[self._events_sent :]:
            plain = _plain(event)
            self.events.append(plain)
            out.append({"type": "event", "event": plain})
        self._events_sent = len(events)
        outcomes, self._outcomes = self._outcomes, []
        for entry in outcomes:
            plain = _plain(entry)
            if plain.get("taken"):
                self.taken += 1
            else:
                self.dropped += 1
            self.commands.append(plain)
            out.append({"type": "event", "command": plain})
        passed = self._passed_marks()
        if self.truth:
            out.extend({"type": "event", "truth_event": mark} for mark in passed)
        return out

    def tick(self, wall_s: float = TICK_S) -> list[dict[str, Any]]:
        """Move the hole in progress by ``speed × wall_s`` and give the messages of
        that stretch. Nothing while the session is paused."""
        with self.lock:
            if not self.running or not self.hole_open or self.run_id is not None:
                return []
            run = self._run
            assert run is not None
            if self.speed is None:
                until = time.perf_counter() + MAX_BUDGET_S
                alive = True
                while alive and time.perf_counter() < until:
                    alive = self.session.advance(MAX_STEP_S)
            else:
                alive = self.session.advance(self.speed * wall_s)
            out = self._drain()
            if not alive:
                self.running = False
                self._end_reason = run.end_reason
                out.append(
                    {
                        "type": "hole_done",
                        "hole_id": run.hole.hole_id,
                        "end_reason": run.end_reason,
                        "t_s": _number(run.hole_time_s),
                        "bottom_m": _number(self._last.get("bottom_m", 0.0)),
                        "remaining": self.session.remaining,
                    }
                )
            out.append(self.status())
            return out

    def handle(self, message: Any) -> list[dict[str, Any]]:
        """Take a message of the screen (all but ``finish``) and give the answer."""
        with self.lock:
            try:
                out = self._handle(message)
            except ValidationError as error:
                text = "; ".join(
                    ".".join(str(part) for part in e["loc"]) + ": " + e["msg"]
                    for e in error.errors()
                )
                return [{"type": "error", "code": "invalid_request", "message": text}]
            except ValueError as error:
                return [{"type": "error", "code": "invalid_request", "message": str(error)}]
            return [*out, *self._drain(), self.status()]

    def _handle(self, message: Any) -> list[dict[str, Any]]:
        if not isinstance(message, dict) or not isinstance(message.get("type"), str):
            raise ValueError("a message is an object with a type")
        if self.run_id is not None:
            raise ValueError("the session is finished")
        kind = message["type"]
        if kind == "start":
            if not self.hole_open:
                raise ValueError("the hole is done: start the next hole or finish")
            self.running = True
        elif kind == "pause":
            self.running = False
        elif kind == "speed":
            value = message.get("value")
            if value == "max":
                self.speed = None
            elif isinstance(value, int | float) and float(value) in SPEEDS:
                self.speed = float(value)
            else:
                raise ValueError(f"speed is one of {[*SPEEDS, 'max']}")
        elif kind == "truth":
            on = message.get("on")
            if not isinstance(on, bool):
                raise ValueError("on is true or false")
            self.truth = on
            # On: the rock of the hole in progress. Off: the screen drops what it has.
            return [{"type": "truth", "on": on}, *([self.hole_message()] if on else [])]
        elif kind == "next_hole":
            if self.hole_open:
                raise ValueError("the hole in progress is not done")
            if not self._open_hole():
                raise ValueError("there is no hole left")
            self.running = True
            return [self.hole_message()]
        elif kind in ("set", "mode", "command"):
            self._submit(kind, message)
        else:
            raise ValueError(f"unknown message type '{kind}'")
        return []

    def _submit(self, kind: str, message: dict[str, Any]) -> None:
        if not self.hole_open:
            raise ValueError("no hole is in progress")
        if kind == "set":
            names = [name for name, *_ in _SETTINGS]
            command = {"type": "set"} | {k: message[k] for k in names if k in message}
        elif kind == "mode":
            command = {"type": "mode", "mode": message.get("mode")}
            command |= {k: message[k] for k in _MODE_TARGETS.values() if k in message}
        else:
            name = message.get("command")
            if name not in ("flush_only", "stop", "reenter", "abort"):
                raise ValueError("command is one of flush_only, stop, reenter, abort")
            command = {"type": name}
            if name in ("flush_only", "stop"):
                command["duration_s"] = message.get("duration_s", DEFAULT_DURATION_S)
            elif name == "abort":
                command["reason"] = message.get("reason", "stopped")
        # hole_id and t_s are stamped by the session; the model checks the rest.
        run = self.session.run
        assert run is not None
        CommandConfig.model_validate(command | {"hole_id": run.hole.hole_id, "t_s": 0.0})
        self.session.submit(command)

    def finish(self) -> RunResult:
        """End the run: the hole in progress is aborted, holes that were not started
        are left out. The caller writes the tables and sets :attr:`run_id`."""
        with self.lock:
            self.running = False
            return self.session.finish()


class Sessions:
    """The sessions of one server."""

    def __init__(self, limit: int = MAX_SESSIONS, idle_s: float = IDLE_S) -> None:
        self.limit = limit
        self.idle_s = idle_s
        self._sessions: dict[str, LiveSession] = {}
        self._lock = threading.Lock()

    def sweep(self) -> None:
        """Drop the sessions that nobody has been connected to for a while."""
        now = time.monotonic()
        with self._lock:
            for key, session in list(self._sessions.items()):
                if not session.connected and now - session.left_at >= self.idle_s:
                    del self._sessions[key]

    def create(
        self,
        cfg: Scenario,
        truth: bool,
        name: str,
        title: str | None = None,
        speed: float = 1.0,
    ) -> LiveSession:
        self.sweep()
        with self._lock:
            if len(self._sessions) >= self.limit:
                raise ApiError(
                    409,
                    "too_many_sessions",
                    f"{self.limit} sessions are open: finish one, or wait until an "
                    "abandoned one is dropped",
                )
        try:
            session = LiveSession(secrets.token_hex(6), cfg, truth, name, title, speed)
        except ValueError as error:
            raise ApiError(422, "invalid_scenario", str(error)) from None
        with self._lock:
            self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> LiveSession:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise ApiError(404, "not_found", f"no such session: {session_id}")
        return session

    def remove(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def left(self, session: LiveSession) -> None:
        """The connection of a session went away: it pauses, and it is dropped if
        nobody comes back."""
        session.connected = False
        session.running = False
        session.left_at = time.monotonic()
        timer = threading.Timer(self.idle_s + 1.0, self.sweep)
        timer.daemon = True
        timer.start()

    def __len__(self) -> int:
        with self._lock:
            return len(self._sessions)
