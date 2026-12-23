"""Manual control of a run (docs/PHASE4.md, design 5): the holes of a scenario are
drilled one after the other while the caller advances the clock and gives commands.

The session records every command with the clock of its hole. :meth:`ManualSession.scenario`
gives the scenario that plays the session back: ``run_scenario`` of it writes the same
tables, byte for byte.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from mwd_sim import units
from mwd_sim.config import CommandConfig, Scenario
from mwd_sim.drilling.pattern import Hole, generate_holes
from mwd_sim.engine.run import HoleContext, RunAssembly, RunResult, command_problem
from mwd_sim.engine.time_domain import HoleRun, build_plan
from mwd_sim.equipment.rig_config import setting_window
from mwd_sim.measurement.logger import IntervalRow

_SETTINGS = (
    ("feed_pressure_bar", "feed_pressure_pa", lambda v: float(units.bar_to_pa(v))),
    ("rpm", "omega_rad_s", lambda v: float(units.rpm_to_rad_s(v))),
    ("percussion_pressure_bar", "percussion_pressure_pa", lambda v: float(units.bar_to_pa(v))),
)


def _hole_list(holes: list[Hole]) -> dict[str, Any]:
    """A ``hole_list`` pattern of the given holes."""
    return {
        "type": "hole_list",
        "holes": [
            {
                "hole_id": hole.hole_id,
                "collar_m": list(hole.collar_m),
                "theta_deg": hole.theta_deg,
                "az_deg": hole.az_deg,
                "length_m": hole.length_m,
                "config_id": hole.config_id,
            }
            for hole in holes
        ],
    }


def _same_geometry(a: list[Hole], b: list[Hole]) -> bool:
    return len(a) == len(b) and all(
        (x.hole_id, x.index, x.collar_m, x.direction, x.length_m, x.theta_deg, x.az_deg)
        == (y.hole_id, y.index, y.collar_m, y.direction, y.length_m, y.theta_deg, y.az_deg)
        for x, y in zip(a, b, strict=True)
    )


class ManualSession:
    """A run that is drilled by hand.

    ``advance`` moves the clock of the hole in progress (and starts the next hole when
    none is in progress, unless ``auto_next`` is off), ``submit`` gives a command,
    ``finish`` ends the run and ``scenario`` gives the scenario that plays it back.
    Callbacks: ``on_sample`` (one dict per sample of the time log), ``on_interval``
    (a closed row of the depth log), ``on_command`` (what became of a command).
    """

    def __init__(
        self,
        cfg: Scenario,
        auto_next: bool = True,
        on_sample: Callable[[dict[str, Any]], None] | None = None,
        on_interval: Callable[[IntervalRow], None] | None = None,
        on_command: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        if not cfg.engine.time_domain:
            raise ValueError("engine.kind: manual control needs the time_domain engine")
        if len(cfg.equipment) != 1:
            raise ValueError(
                f"equipment: manual control takes one configuration, not {len(cfg.equipment)}"
            )
        # A hole_list that names every hole must give the very same holes, or the
        # scenario of a session that stops early would not play it back. Where it does
        # not (a fan gives directions, not angles), the session drills the hole list.
        if cfg.pattern.type != "hole_list":
            holes = generate_holes(cfg.pattern, cfg.config_ids)
            listed = Scenario.model_validate(self._dump(cfg) | {"pattern": _hole_list(holes)})
            if not _same_geometry(holes, generate_holes(listed.pattern, listed.config_ids)):
                cfg = listed
        self.cfg = cfg
        self.auto_next = auto_next
        self.on_sample = on_sample
        self.on_interval = on_interval
        self.on_command = on_command
        self._assembly = RunAssembly(cfg)
        self._next = 0  # index of the next hole in drilling order
        self._context: HoleContext | None = None
        self._run: HoleRun | None = None
        self._target_s = 0.0  # where the clock of the hole in progress should be
        self._queues: dict[str, list[CommandConfig]] = {}  # per hole, as applied
        self._result: RunResult | None = None

    @staticmethod
    def _dump(cfg: Scenario) -> dict[str, Any]:
        return cfg.model_dump(mode="json", by_alias=True, exclude_unset=True)

    # ------------------------------------------------------------------- state

    @property
    def rig(self) -> Any:
        return self._assembly.rigs[0]

    @property
    def grid(self) -> Any:
        """The rock grid of the run. Truth: not for the controller or the logger."""
        return self._assembly.grid

    @property
    def holes(self) -> list[Hole]:
        """All holes of the scenario in drilling order."""
        return self._assembly.order

    @property
    def hole(self) -> Hole | None:
        """The hole in progress."""
        return self._context.hole if self._context is not None else None

    @property
    def run(self) -> HoleRun | None:
        """The engine of the hole in progress."""
        return self._run

    @property
    def holes_done(self) -> int:
        return self._next - (1 if self._run is not None else 0)

    @property
    def finished(self) -> bool:
        return self._result is not None

    @property
    def remaining(self) -> int:
        """Holes that have not been started."""
        return len(self._assembly.order) - self._next

    @property
    def command_log(self) -> list[dict[str, Any]]:
        """What became of the commands so far: hole_id, t_s, type, taken, note."""
        current = self._run.command_log if self._run is not None else []
        return self._assembly.commands + current

    def limits(self) -> dict[str, tuple[float, float]]:
        """Bounds of the settings in SI units (the operating limits)."""
        return setting_window(self.rig)

    # ----------------------------------------------------------------- drilling

    def next_hole(self) -> Hole | None:
        """Start the next hole. Returns it, or None if every hole has been started.
        A hole in progress must be done first."""
        self._check_open()
        if self._run is not None:
            raise ValueError(f"hole {self._run.hole.hole_id} is still in progress")
        order = self._assembly.order
        if self._next >= len(order):
            return None
        a = self._assembly
        context = a.context(order[self._next])
        plan = build_plan(
            context.hole,
            a.grid,
            context.rig,
            context.model,
            self.cfg,
            context.rngs,
            context.operator_factors,
        )
        run = HoleRun(
            plan,
            context.rig,
            context.model,
            context.state,
            self.cfg,
            context.rngs,
            on_sample=self.on_sample,
            on_interval=self.on_interval,
        )
        run.on_command = self.on_command
        self._context, self._run = context, run
        self._next += 1
        self._target_s = 0.0
        return context.hole

    def advance(self, seconds: float) -> bool:
        """Move the clock of the hole in progress by ``seconds``. Returns True while
        the hole is in progress; False when it is done (its tables are taken then) or
        when there is no hole left to start."""
        self._check_open()
        if seconds < 0:
            raise ValueError("seconds must not be negative")
        if self._run is None and (not self.auto_next or self.next_hole() is None):
            return False
        run = self._run
        assert run is not None
        self._target_s += seconds
        if run.advance(run.t0 + self._target_s):
            self._close_hole()
            return False
        return True

    def submit(self, command: CommandConfig | dict[str, Any]) -> CommandConfig:
        """Give a command to the hole in progress, stamped with the clock of the hole.
        Settings are cut to the operating limits. Returns the command as recorded;
        what became of it follows through ``on_command`` and :attr:`command_log`."""
        self._check_open()
        run = self._run
        if run is None:
            raise ValueError("no hole is in progress")
        data = (
            command.model_dump(exclude_none=True)
            if isinstance(command, CommandConfig)
            else {key: value for key, value in command.items() if value is not None}
        )
        data |= {"hole_id": run.hole.hole_id, "t_s": run.hole_time_s}
        stamped = CommandConfig.model_validate(data)
        if stamped.type == "set":
            stamped = self._cut(stamped)
        problem = command_problem(stamped, self.rig)
        if problem:
            raise ValueError(f"command{problem}")
        run.submit(stamped)
        return stamped

    def _cut(self, command: CommandConfig) -> CommandConfig:
        """A ``set`` command with its values inside the operating limits. The values
        stay in the units of the scenario, so that playing back reads the same numbers."""
        window = setting_window(self.rig)
        update: dict[str, float] = {}
        for field_name, name, to_si in _SETTINGS:
            value = getattr(command, field_name)
            if value is None or name not in window:
                continue
            low, high = window[name]
            cut = value
            # Step by step, so that the value read back in SI does not pass the limit
            # by a rounding error of the unit conversion.
            if to_si(cut) > high:
                cut = high / to_si(1.0)
                while to_si(cut) > high:
                    cut = math.nextafter(cut, -math.inf)
            elif to_si(cut) < low:
                cut = low / to_si(1.0)
                while to_si(cut) < low:
                    cut = math.nextafter(cut, math.inf)
            if cut != value:
                update[field_name] = cut
        return command.model_copy(update=update) if update else command

    def _close_hole(self) -> None:
        assert self._run is not None and self._context is not None
        self._queues[self._run.hole.hole_id] = self._run.commands
        self._assembly.add(self._context, self._run.output())
        self._run = self._context = None

    def finish(self) -> RunResult:
        """End the run: a hole in progress is aborted (``reason: stopped``), holes that
        were not started are left out. Returns the tables of the run."""
        if self._result is not None:
            return self._result
        run = self._run
        if run is not None:
            self.submit({"type": "abort", "reason": "stopped"})
            run.run()
            self._close_hole()
        scenario = self.scenario()
        started = self._assembly.order[: self._next]
        ids = {hole.hole_id for hole in started}
        holes = [hole for hole in self._assembly.holes if hole.hole_id in ids]
        self._result = self._assembly.finish(scenario, holes)
        return self._result

    def scenario(self) -> Scenario:
        """The scenario that plays the session back: the scenario of the session with
        the recorded commands in ``operation.commands`` and, if holes were not started,
        with the pattern as the list of the holes that were."""
        data = self._dump(self.cfg)
        started = self._assembly.order[: self._next]
        if len(started) < len(self._assembly.order):
            ids = {hole.hole_id for hole in started}
            data["pattern"] = _hole_list([h for h in self._assembly.holes if h.hole_id in ids])
        commands = [
            command.model_dump(mode="json", exclude_none=True)
            for hole in started
            for command in self._hole_commands(hole.hole_id)
        ]
        operation = dict(data.get("operation", {}))
        if commands:
            operation["commands"] = commands
        else:
            operation.pop("commands", None)
        if operation:
            data["operation"] = operation
        else:
            data.pop("operation", None)
        return Scenario.model_validate(data)

    def _hole_commands(self, hole_id: str) -> list[CommandConfig]:
        """Commands of one hole in the order in which the engine applies them."""
        if self._run is not None and self._run.hole.hole_id == hole_id:
            return self._run.commands
        return self._queues.get(hole_id, [])

    def _check_open(self) -> None:
        if self._result is not None:
            raise ValueError("the session is finished")
