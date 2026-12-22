"""A whole run: random streams, drilling order, bit changes and the tables of the data
contract (docs/ARCHITECTURE.md §4). Both engines share this module; ``cfg.engine.kind``
selects the function that computes one hole.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from mwd_sim.config import CommandConfig, Scenario, Seeds
from mwd_sim.contract import tables
from mwd_sim.drilling.pattern import Hole, check_holes_in_grid, generate_holes
from mwd_sim.engine import effects as fx
from mwd_sim.engine.controls import draw_operator_factors
from mwd_sim.equipment.rig_config import RigConfig, setting_window
from mwd_sim.geology.build import build_grid
from mwd_sim.geology.grid import RockGrid
from mwd_sim.geology.joints import joints_table, planes_from_config
from mwd_sim.geology.labels import make_labels
from mwd_sim.interaction import make_model
from mwd_sim.measurement import channels as ch
from mwd_sim.measurement import quality as q
from mwd_sim.trajectory.plan import measured_survey, plan_survey, true_survey, with_paths

# Independent random streams, keyed so that changing the number or order of holes
# does not change the geology (docs/ARCHITECTURE.md §8).
_STREAM_GEOLOGY, _STREAM_RIG, _STREAM_HOLE, _STREAM_OPERATOR, _STREAM_LABEL = range(5)
PASS_ID = 1  # first pass of a hole


def _rng(seed: int, *key: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence(seed, spawn_key=key))


@dataclass(frozen=True)
class HoleRngs:
    """Random streams of one hole. Commands and bit life follow the operation seed,
    the sensor model the sensor seed. With one seed for everything these are the
    three children that Phase 1 spawned from the hole stream."""

    controls: np.random.Generator
    sensor: np.random.Generator
    bit: np.random.Generator

    @classmethod
    def for_hole(cls, seeds: Seeds, hole_index: int) -> HoleRngs:
        return cls(
            controls=_rng(seeds.operation, _STREAM_HOLE, hole_index, 0),
            sensor=_rng(seeds.sensor, _STREAM_HOLE, hole_index, 1),
            bit=_rng(seeds.operation, _STREAM_HOLE, hole_index, 2),
        )


@dataclass
class ConfigState:
    """State of one configuration, carried from hole to hole in drilling order."""

    config_id: str
    run_index: int = 1
    bit_drilled_m: float = 0.0
    bit_abrasive_m: float = 0.0  # eq. E1 (simple_v0)
    wear_w: float = 0.0  # eq. C4 (kit_v1)
    eta_wear: float = 1.0
    bit_life_m: float = float("inf")
    clock_s: float = 0.0
    holes_drilled: int = 0
    run_t_start_s: float = 0.0
    run_hole_first: str | None = None
    run_hole_last: str | None = None
    seq: int = 0  # last sequence number of the time log

    @property
    def run_id(self) -> str:
        return f"{self.config_id}-B{self.run_index:02d}"


@dataclass(frozen=True)
class HoleOutput:
    """Tables of one hole. ``steps`` holds what the engine keeps for tests: the per-step
    arrays of the quasi-static engine or the totals of a time-domain run."""

    interval: pd.DataFrame
    interval_truth: pd.DataFrame
    events: list[dict[str, Any]]
    truth_events: list[dict[str, Any]]
    t_start_s: float
    t_end_s: float
    steps: Any
    end_reason: str = "planned_depth"
    sample: pd.DataFrame | None = None  # time log (time-domain engine, ``time+depth``)
    sample_truth: pd.DataFrame | None = None
    commands: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class RunResult:
    """Result of one run: the tables of the data contract plus the rock grid."""

    scenario: Scenario
    grid: RockGrid
    holes: list[Hole]
    rig_configs: list[RigConfig]
    log: dict[str, pd.DataFrame]
    truth: dict[str, pd.DataFrame]
    steps: dict[str, Any] = field(default_factory=dict, repr=False)
    # Commands by time and what became of them: hole_id, t_s, type, taken, note.
    commands: list[dict[str, Any]] = field(default_factory=list, repr=False)

    @property
    def name(self) -> str:
        return self.scenario.name

    @property
    def interval(self) -> pd.DataFrame:
        return self.log["interval"]

    @property
    def interval_truth(self) -> pd.DataFrame:
        return self.truth["interval_truth"]


# ------------------------------------------------------------------------ whole run


def _finish_run(state: ConfigState, rig: RigConfig, reason: str) -> tuple[dict, dict]:
    """``tool_run`` and ``tool_truth`` rows of the bit that is on the rig."""
    run = {
        "run_id": state.run_id,
        "config_id": rig.config_id,
        "bit_type": rig.bit_type,
        "t_start_s": state.run_t_start_s,
        "t_end_s": state.clock_s,
        "hole_first": state.run_hole_first,
        "hole_last": state.run_hole_last,
        "drilled_m": state.bit_drilled_m,
        "regrind_count": 0,
        "bit_d_measured_m": rig.bit_d_m,
        "change_reason": reason,
    }
    truth = {
        "run_id": state.run_id,
        "wear_w_end": state.wear_w,
        "eta_wear_end": state.eta_wear,
        "bit_d_true_m": rig.bit_d_m,
        "bit_life_m": state.bit_life_m if np.isfinite(state.bit_life_m) else np.nan,
    }
    return run, truth


def _replace_bit(state: ConfigState, cfg: Scenario, rng: np.random.Generator) -> None:
    """Fit a new bit: a new ``run_id`` that starts without wear (docs/PHYSICS.md §6)."""
    state.run_index += 1
    state.bit_drilled_m = 0.0
    state.bit_abrasive_m = 0.0
    state.wear_w = 0.0
    state.eta_wear = 1.0
    state.bit_life_m = fx.draw_bit_life_m(cfg.effects.bit_wear, rng)
    state.run_t_start_s = state.clock_s
    state.run_hole_first = None
    state.run_hole_last = None


def _hole_table(
    cfg: Scenario,
    holes: list[Hole],
    times: dict[str, tuple[float, float]],
    reasons: dict[str, str],
) -> pd.DataFrame:
    rows = []
    for hole in holes:
        e, n_, u = hole.collar_m
        t_start, t_end = times.get(hole.hole_id, (np.nan, np.nan))
        rows.append(
            {
                "hole_id": hole.hole_id,
                "site": cfg.name,
                "config_id": hole.config_id,
                "order": hole.order,
                "plan_e_m": e,
                "plan_n_m": n_,
                "plan_u_m": u,
                "collar_e_m": e,
                "collar_n_m": n_,
                "collar_u_m": u,
                "crs": "local ENU, m",
                "plan_theta_deg": hole.theta_deg,
                "plan_az_deg": hole.az_deg,
                "plan_length_m": hole.length_m,
                "t_start_s": t_start,
                "t_end_s": t_end,
                "end_reason": reasons.get(hole.hole_id),
            }
        )
    return pd.DataFrame(rows)


def rig_config_table(rigs: list[RigConfig]) -> pd.DataFrame:
    """``rig_config`` rows: what the site knows about each configuration (nominal values)."""
    rows = []
    for rig in rigs:
        nominal = rig.nominal
        rows.append(
            {
                "config_id": rig.config_id,
                "rig_id": rig.rig_id,
                "boom_id": rig.boom_id,
                "profile": rig.profile.profile if rig.profile else None,
                "method": rig.method,
                "motor": rig.motor.motor if rig.motor else None,
                "bit_type": rig.bit_type,
                "bit_d_nominal_m": rig.bit_d_m,
                "rod_length_m": nominal.string.rod_length_m,
                "rod_mass_kg_per_m": nominal.string.rod_mass_kg_per_m,
                "pipe_od_m": nominal.string.pipe_od_m,
                "flushing": rig.flushing,
                "feed_area_A_m2": nominal.feed.area_a_m2,
                "feed_area_B_m2": nominal.feed.area_b_m2,
                "feed_ratio": nominal.feed.ratio,
                "feed_eff": nominal.feed.efficiency,
                "rot_disp_m3_per_rev": nominal.rotation.disp_m3_per_rev,
                "rot_ratio": nominal.rotation.ratio,
                "log_mode": rig.logger.log_mode,
                "time_rate_hz": rig.logger.time_rate_hz,
                "depth_interval_m": rig.logger.depth_interval_m,
                "exports_state": rig.logger.exports_state,
                "calib_wob": rig.logger.calib_wob,
                "calib_torque": rig.logger.calib_torque,
            }
        )
    return pd.DataFrame(rows)


def apply_quality(
    interval: pd.DataFrame,
    rigs: list[RigConfig],
    surveyed_holes: set[str],
    from_samples: bool = False,
) -> pd.DataFrame:
    """Fill ``quality`` and the ``qfrac_*`` columns of a depth log.

    Bits 4, 16, 256 and 1024 follow from the measured columns (the checker uses the
    same rules); bits 32 and 128 come from the engine and are already in the frame.
    With ``from_samples`` the saturation (bit 16) was judged sample by sample by the
    logger of the time-domain engine and is in the frame as well.
    """
    frame = interval.copy()
    measured = [name for name in ch.MEASURED_ORDER if name in frame.columns]
    ranges = {
        rig.config_id: {name: spec.range for name, spec in rig.sensors.items()} for rig in rigs
    }
    bit = q.QualityBit
    fractions = {
        int(bit.NON_DRILLING): q.non_drilling_fraction(frame),
        int(bit.SATURATED): q.saturated(frame, ranges).astype(float),
        int(bit.LONG_GAP): q.long_gap(frame, measured).astype(float),
        int(bit.POSITION_UNCERTAIN): q.position_uncertain(frame, surveyed_holes).astype(float),
    }
    if from_samples:
        del fractions[int(bit.SATURATED)]
    for value in q.LOGGER_BITS:
        column = q.qfrac_column(value)
        if value in fractions:
            frame[column] = fractions[value]
        elif column not in frame.columns:
            frame[column] = 0.0
        else:
            fractions[value] = frame[column].to_numpy(dtype=float)
    frame["quality"] = q.combine(fractions, len(frame))
    return frame


def _hole_engine(kind: str) -> Any:
    """Function that computes one hole for an engine kind. Imported here because the
    engines import the shared classes of this module."""
    if kind == "quasi_static":
        from mwd_sim.engine.quasi_static import simulate_hole

        return simulate_hole
    from mwd_sim.engine import time_domain

    return time_domain.simulate_hole


def _check_hole_ids(cfg: Scenario, holes: list[Hole], rigs: list[RigConfig]) -> None:
    """Actions, commands and injections that name a hole must name one of the pattern;
    the settings of a command must lie inside the operating limits of the
    configuration that drills the hole."""
    by_id = {hole.hole_id: hole for hole in holes}
    named = (
        [
            (f"operation.actions[{i}]", action.hole_id)
            for i, action in enumerate(cfg.operation.actions)
        ]
        + [
            (f"operation.commands[{i}]", command.hole_id)
            for i, command in enumerate(cfg.operation.commands)
        ]
        + [
            (f"effects.injections[{i}]", getattr(injection, "hole_id", None))
            for i, injection in enumerate(cfg.effects.injections)
        ]
    )
    for where, hole_id in named:
        if hole_id is not None and hole_id not in by_id:
            raise ValueError(f"{where}.hole_id '{hole_id}' is not a hole of the pattern")
    rig_by_id = {rig.config_id: rig for rig in rigs}
    for i, command in enumerate(cfg.operation.commands):
        rig = rig_by_id[by_id[command.hole_id].config_id]
        problem = command_problem(command, rig)
        if problem:
            raise ValueError(f"operation.commands[{i}]{problem}")


_SETTING_FIELDS = {
    "feed_pressure_pa": ("feed_pressure_bar", 1e-5, "bar"),
    "omega_rad_s": ("rpm", 60.0 / (2.0 * np.pi), "rpm"),
    "percussion_pressure_pa": ("percussion_pressure_bar", 1e-5, "bar"),
}


def command_problem(command: CommandConfig, rig: RigConfig) -> str:
    """What is wrong with a command for the configuration that takes it: an empty
    string, or a text that starts with the field (``.rpm: ...``)."""
    values = command.values()
    if command.type == "set":
        window = setting_window(rig)
        for name, (field_name, scale, unit) in _SETTING_FIELDS.items():
            if name not in values:
                continue
            if name not in window:
                return f".{field_name}: not a setting of method {rig.method}"
            low, high = window[name]
            value = values[name]
            if not low * (1 - 1e-9) <= value <= high * (1 + 1e-9):
                top = "no upper limit" if high == np.inf else f"{high * scale:.6g} {unit}"
                return (
                    f".{field_name}: {value * scale:.6g} {unit} is outside the operating "
                    f"limits of configuration '{rig.config_id}' "
                    f"({low * scale:.6g} {unit} to {top})"
                )
    elif command.type == "mode":
        if command.mode == "const_rop" and "rop_m_s" not in values and "rop_m_s" not in rig.control:
            return ".rop_m_per_min: mode const_rop needs a target rate"
        if (
            command.mode == "rot_pressure_feed"
            and "rot_pressure_pa" not in values
            and "rot_pressure_pa" not in rig.control
        ):
            return ".rot_pressure_bar: mode rot_pressure_feed needs a reference pressure"
    return ""


def plan_holes(cfg: Scenario, rigs: list[RigConfig] | None = None) -> list[Hole]:
    """The holes of a scenario with their paths, checked against the rock grid and the
    hole names that actions, commands and injections use. Builds no rock."""
    seeds = cfg.seeds
    holes = with_paths(
        generate_holes(cfg.pattern, cfg.config_ids),
        cfg.effects.deviation,
        cfg.survey.measured,
        lambda index: _rng(seeds.operation, _STREAM_HOLE, index, 3),
        lambda index: _rng(seeds.sensor, _STREAM_HOLE, index, 4),
    )
    check_holes_in_grid(holes, cfg.geology.grid)
    _check_hole_ids(cfg, holes, cfg.rig_configs() if rigs is None else rigs)
    return holes


def geology_grid(geology: Any, seed: int) -> RockGrid:
    """The rock grid of a scenario: its geology section and the geology seed. A run
    and a preview of the same scenario build the same grid."""
    return build_grid(geology, _rng(seed, _STREAM_GEOLOGY))


@dataclass(frozen=True)
class HoleContext:
    """What the engine needs to drill one hole of a run."""

    hole: Hole
    rig: RigConfig
    model: Any
    state: ConfigState
    rngs: HoleRngs
    operator_factors: dict[str, float]


class RunAssembly:
    """A run in three steps (docs/PHASE4.md, design 5): start it, add one hole after
    the other, finish it. ``run_scenario`` and manual control share it.

    Starting builds the holes, the rock grid and the state of every configuration.
    ``order`` is the drilling order: configuration by configuration (scenario order),
    each in its own drilling order. Holes must be added in that order.
    """

    def __init__(self, cfg: Scenario, keep_steps: bool = False) -> None:
        self.cfg = cfg
        self.keep_steps = keep_steps
        seeds = cfg.seeds
        self.rigs = cfg.rig_configs()
        self.holes = plan_holes(cfg, self.rigs)
        self.grid = geology_grid(cfg.geology, seeds.geology)
        operators = list(dict.fromkeys(rig.operator_id for rig in self.rigs))
        self._operator_factors = {
            operator: draw_operator_factors(
                cfg.effects.control_variation.operator_cv,
                _rng(seeds.operation, _STREAM_OPERATOR, i),
            )
            for i, operator in enumerate(operators)
        }
        wear = cfg.effects.bit_wear
        self._rig = {rig.config_id: rig for rig in self.rigs}
        self._model = {rig.config_id: make_model(rig, cfg) for rig in self.rigs}
        self._state: dict[str, ConfigState] = {}
        for rig_index, rig in enumerate(self.rigs):
            state = ConfigState(config_id=rig.config_id)
            if wear.enabled:
                state.bit_life_m = fx.draw_bit_life_m(
                    wear, _rng(seeds.operation, _STREAM_RIG, rig_index)
                )
            self._state[rig.config_id] = state
        self.order = [
            hole
            for rig in self.rigs
            for hole in sorted(
                (h for h in self.holes if h.config_id == rig.config_id), key=lambda h: h.order
            )
        ]
        self.intervals: list[pd.DataFrame] = []
        self.truths: list[pd.DataFrame] = []
        self.events: list[dict[str, Any]] = []
        self.truth_events: list[dict[str, Any]] = []
        self._runs: dict[str, list[dict[str, Any]]] = {rig.config_id: [] for rig in self.rigs}
        self._run_truths: dict[str, list[dict[str, Any]]] = {r.config_id: [] for r in self.rigs}
        self.times: dict[str, tuple[float, float]] = {}
        self.reasons: dict[str, str] = {}
        self.steps: dict[str, Any] = {}
        self.samples: list[pd.DataFrame] = []
        self.sample_truths: list[pd.DataFrame] = []
        self.commands: list[dict[str, Any]] = []

    def context(self, hole: Hole) -> HoleContext:
        """The configuration, model, state and random streams that drill ``hole``."""
        rig = self._rig[hole.config_id]
        return HoleContext(
            hole,
            rig,
            self._model[rig.config_id],
            self._state[rig.config_id],
            HoleRngs.for_hole(self.cfg.seeds, hole.index),
            self._operator_factors[rig.operator_id],
        )

    def add(self, context: HoleContext, out: HoleOutput) -> None:
        """Take the tables of a finished hole and change the bit if it is worn."""
        hole, rig, state = context.hole, context.rig, context.state
        self.intervals.append(out.interval)
        self.truths.append(out.interval_truth)
        self.events.extend(out.events)
        self.truth_events.extend(out.truth_events)
        self.times[hole.hole_id] = (out.t_start_s, out.t_end_s)
        self.reasons[hole.hole_id] = out.end_reason
        self.commands.extend(out.commands)
        if out.sample is not None and out.sample_truth is not None:
            self.samples.append(out.sample)
            self.sample_truths.append(out.sample_truth)
        if self.keep_steps:
            self.steps[hole.hole_id] = out.steps
        # A worn bit is replaced before the next hole (docs/v0/PHYSICS.md §5.2).
        if self.cfg.effects.bit_wear.enabled and state.bit_drilled_m > state.bit_life_m:
            run, run_truth = _finish_run(state, rig, "worn")
            self._runs[rig.config_id].append(run)
            self._run_truths[rig.config_id].append(run_truth)
            self.events.append(
                {
                    "hole_id": hole.hole_id,
                    "pass_id": PASS_ID,
                    "t_start_s": out.t_end_s,
                    "t_end_s": state.clock_s,
                    "type": "bit_change",
                    "source": "operator",
                    "result": "new_bit",
                }
            )
            _replace_bit(state, self.cfg, context.rngs.bit)

    def finish(self, cfg: Scenario | None = None, holes: list[Hole] | None = None) -> RunResult:
        """The tables of the data contract. ``cfg`` and ``holes`` replace the scenario
        and the hole list of the result: manual control gives the scenario that
        reproduces what was drilled, with the holes that were started."""
        cfg = self.cfg if cfg is None else cfg
        holes = self.holes if holes is None else holes
        rigs, grid, seeds = self.rigs, self.grid, cfg.seeds
        intervals, truths = self.intervals, self.truths
        events, truth_events = self.events, self.truth_events
        times, reasons = self.times, self.reasons
        samples, sample_truths = self.samples, self.sample_truths
        runs: list[dict[str, Any]] = []
        run_truths: list[dict[str, Any]] = []
        for rig in rigs:
            state = self._state[rig.config_id]
            runs.extend(self._runs[rig.config_id])
            run_truths.extend(self._run_truths[rig.config_id])
            if state.run_hole_first is not None:
                run, run_truth = _finish_run(state, rig, "")
                runs.append(run)
                run_truths.append(run_truth)

        survey = plan_survey(holes)
        if cfg.survey.measured.enabled:
            survey = pd.concat(
                [survey, measured_survey(holes, cfg.survey.measured.sigma_deg)], ignore_index=True
            )
        interval = pd.concat(intervals, ignore_index=True) if intervals else pd.DataFrame()
        if len(interval):
            interval = apply_quality(
                interval, rigs, set(survey["hole_id"]), from_samples=cfg.engine.time_domain
            )
        event = pd.DataFrame(events)
        event.insert(0, "event_id", np.arange(1, len(event) + 1))
        event_truth = pd.DataFrame(truth_events)
        event_truth.insert(0, "event_id", np.arange(1, len(event_truth) + 1))

        log = {
            "rig_config": rig_config_table(rigs),
            "hole": _hole_table(cfg, holes, times, reasons),
            "survey": survey,
            "tool_run": pd.DataFrame(runs),
            "event": event,
            "interval": interval,
        }
        if cfg.labels:
            log["label"] = make_labels(
                cfg.labels,
                holes,
                grid,
                cfg.engine.dz_m,
                lambda *key: _rng(seeds.geology, _STREAM_LABEL, *key),
            )
        truth = {
            "interval_truth": pd.concat(truths, ignore_index=True) if truths else pd.DataFrame(),
            "event_truth": event_truth,
            "tool_truth": pd.DataFrame(run_truths),
        }
        if samples:
            log["sample"] = pd.concat(samples, ignore_index=True)
            truth["sample_truth"] = pd.concat(sample_truths, ignore_index=True)
        planes = planes_from_config(cfg.geology.features)
        if planes:
            truth["joints"] = joints_table(planes)
        if cfg.effects.deviation.enabled:
            truth["survey_truth"] = true_survey(holes)
        return RunResult(
            scenario=cfg,
            grid=grid,
            holes=holes,
            rig_configs=rigs,
            log={name: tables.conform(name, frame) for name, frame in log.items()},
            truth={name: tables.conform(name, frame) for name, frame in truth.items()},
            steps=dict(self.steps),
            commands=list(self.commands),
        )


def run_scenario(
    cfg: Scenario,
    keep_steps: bool = False,
    progress: Callable[[int, int], None] | None = None,
) -> RunResult:
    """Build the rock grid, drill every hole configuration by configuration and collect
    the tables of the data contract.

    Rows are ordered by equipment configuration (scenario order), drilling order and
    depth. Each configuration has its own clock starting at zero, as if all rigs
    started together. ``keep_steps`` keeps the per-step arrays of every hole.
    ``progress`` is called after every hole with the number of holes done and the
    number of holes of the run.
    """
    simulate_hole = _hole_engine(cfg.engine.kind)
    run = RunAssembly(cfg, keep_steps)
    for done, hole in enumerate(run.order, start=1):
        context = run.context(hole)
        out = simulate_hole(
            hole,
            run.grid,
            context.rig,
            context.model,
            context.state,
            cfg,
            context.rngs,
            context.operator_factors,
        )
        run.add(context, out)
        if progress is not None:
            progress(done, len(run.order))
    return run.finish()
