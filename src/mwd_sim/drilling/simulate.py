"""Simulation of one hole and of a whole scenario (docs/v0/ARCHITECTURE.md §4)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from mwd_sim import units
from mwd_sim.config import PERCUSSIVE_CHANNELS, ROTARY_CHANNELS, Scenario, Seeds
from mwd_sim.drilling import effects as fx
from mwd_sim.drilling.controls import draw_operator_factors, generate_controls
from mwd_sim.drilling.logging import RecordGroups, elapsed_time_s
from mwd_sim.drilling.pattern import Hole, check_holes_in_grid, generate_holes
from mwd_sim.geology.build import build_grid
from mwd_sim.geology.grid import RockGrid
from mwd_sim.rigs import PR_KEY, Rig, RigState, make_rig

ID_COLUMNS = ("hole_id", "rig_id", "bit_id", "operator_id")
POSITION_COLUMNS = ("x_m", "y_m", "z_m", "depth_m", "time_s")
TRUTH_COLUMNS = (
    "record_id",
    "unit_id",
    "unit_name",
    "ucs_mpa",
    "abrasivity",
    "fracture_index",
    "is_void",
    "wear_factor",
    "se_mpa",
    "pr_true_m_per_min",
)

# Independent random streams, keyed so that changing the number or order of holes
# does not change the geology (docs/v0/ARCHITECTURE.md §4).
_STREAM_GEOLOGY, _STREAM_RIG, _STREAM_HOLE, _STREAM_OPERATOR = range(4)


def _rng(seed: int, *key: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence(seed, spawn_key=key))


@dataclass(frozen=True)
class HoleRngs:
    """Random streams of one hole. Controls and bit life follow the operation seed,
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


@dataclass(frozen=True)
class SimulationResult:
    scenario: Scenario
    grid: RockGrid
    holes: list[Hole]
    mwd: pd.DataFrame
    truth: pd.DataFrame


def mwd_columns(kinds: set[str]) -> list[str]:
    """Columns of the measured log for a run with the given rig kinds."""
    channels: list[str] = ["pr_m_per_min"]
    for kind, names in (("rotary", ROTARY_CHANNELS), ("percussive", PERCUSSIVE_CHANNELS)):
        if kind in kinds:
            channels += [name for name in names if name not in channels]
    return ["record_id", *ID_COLUMNS, *POSITION_COLUMNS, *channels, "event"]


def simulate_hole(
    hole: Hole,
    grid: RockGrid,
    rig: Rig,
    state: RigState,
    cfg: Scenario,
    rngs: HoleRngs,
    operator_factors: dict[str, float] | None = None,
    samples_per_record: int = 1,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (log rows, truth rows) for one hole and update ``state``.

    Follows the order of docs/v0/PHYSICS.md §5: rock samples -> controls -> drilling
    model -> fracture and void -> wear -> rig limits -> rod change -> logging ->
    sensor noise. The rig limit on torque is applied by lowering the feed force
    before the model is evaluated, which gives the same result because the effects
    in between only scale the penetration rate.
    """
    eff = cfg.effects
    dz = cfg.engine.dz_m
    rng_controls, rng_sensor, rng_bit = rngs.controls, rngs.sensor, rngs.bit

    # Rock samples at the centre of each simulation step (§2.5).
    n = max(1, round(hole.length_m / dz))
    depth = (np.arange(n) + 0.5) * dz
    rock = grid.sample(hole.points(depth), depth)

    # Controls (§5.3, §5.5) and ideal response.
    controls = generate_controls(rig, depth, dz, eff, rng_controls, operator_factors)
    if eff.limits.enabled:
        controls = rig.limit_controls(rock, controls)
    response = dict(rig.response(rock, controls))
    pr = response[PR_KEY].copy()

    # Fracture and void (§5.1).
    if eff.fracture.enabled:
        pr *= fx.fracture_pr_factor(rock.fracture_index, eff.fracture.pr_gain)
    in_void = rock.is_void if eff.void.enabled else np.zeros(n, dtype=bool)
    pr = np.where(in_void, rig.max_feed_speed_m_per_s, pr)
    for key in rig.void_reduced_keys:
        response[key] = np.where(in_void, eff.void.load_factor * response[key], response[key])

    # Bit wear (§5.2). Voids neither wear the bit nor feel the wear.
    abrasive = fx.abrasive_metres(rock.abrasivity, dz, state.bit_abrasive_m, skip=in_void)
    if eff.bit_wear.enabled:
        wear = fx.wear_factor(abrasive[:-1], eff.bit_wear.w_max, eff.bit_wear.wear_length_m)
    else:
        wear = np.ones(n)
    pr = np.where(in_void, pr, pr * wear)

    # Rig limits (§5.4).
    if eff.limits.enabled:
        pr = np.minimum(pr, rig.max_feed_speed_m_per_s)

    # Rod changes (§5.5).
    rod_mask = np.zeros(n, dtype=bool)
    pause_s = np.zeros(n)
    if eff.rod_change.enabled and rig.rod_length_m is not None:
        rod_mask, rod_starts = fx.rod_change_mask(depth, rig.rod_length_m, eff.rod_change.n_samples)
        pr = np.where(rod_mask, 0.0, pr)
        pause_s = rod_starts * eff.rod_change.time_s
    response[PR_KEY] = pr

    # Logging (§6): interval means and time stamps.
    groups = RecordGroups.build(n, samples_per_record)
    n_rec = len(groups)
    rec_depth = groups.mean(depth)
    rec_xyz = hole.points(rec_depth)
    rec_time = state.clock_s + elapsed_time_s(pr, dz, pause_s)[groups.last]
    true_values = {ch.column: groups.mean(response[ch.key]) * ch.scale for ch in rig.channels}
    rec_fracture = groups.mean(rock.fracture_index)

    event = np.full(n_rec, fx.EVENT_NONE, dtype=object)
    if eff.collar.enabled:
        event[rec_depth < eff.collar.length_m] = fx.EVENT_COLLAR
    event[groups.any(rod_mask)] = fx.EVENT_ROD_CHANGE

    # Sensor model (§5.6), applied to the logged records.
    if eff.sensor_noise.enabled:
        fracture_scale = (
            1.0 + eff.fracture.noise_gain * rec_fracture if eff.fracture.enabled else 1.0
        )
        noisy_columns = {ch.column for ch in rig.channels if ch.key in rig.fracture_noisy_keys}
        sensed = fx.apply_sensor(
            true_values,
            gain=rig.sensor_gain,
            noise_scale=dict.fromkeys(noisy_columns, fracture_scale),
            cfg=eff.sensor_noise,
            rng=rng_sensor,
        )
        measured = sensed.values
        event[sensed.spike] = fx.EVENT_SPIKE
        event[sensed.dropout] = fx.EVENT_DROPOUT
    else:
        measured = true_values

    log = pd.DataFrame(
        {
            "hole_id": hole.hole_id,
            "rig_id": rig.id,
            "bit_id": state.bit_id,
            "operator_id": rig.operator_id,
            "x_m": rec_xyz[:, 0],
            "y_m": rec_xyz[:, 1],
            "z_m": rec_xyz[:, 2],
            "depth_m": rec_depth,
            "time_s": rec_time,
            **measured,
            "event": event,
        }
    )
    unit_id = groups.mode(rock.unit_id, len(grid.unit_names))
    truth = pd.DataFrame(
        {
            "unit_id": unit_id,
            "unit_name": np.asarray(grid.unit_names, dtype=object)[unit_id],
            "ucs_mpa": units.pa_to_mpa(groups.mean(rock.ucs_pa)),
            "abrasivity": groups.mean(rock.abrasivity),
            "fracture_index": rec_fracture,
            "is_void": groups.majority(rock.is_void),
            "wear_factor": groups.mean(wear),
            "se_mpa": units.pa_to_mpa(groups.nanmean(rig.specific_energy_pa(rock, response))),
            "pr_true_m_per_min": true_values["pr_m_per_min"],
        }
    )

    # Carry the state to the next hole.
    state.bit_drilled_m += n * dz
    state.bit_abrasive_m = float(abrasive[-1])
    state.clock_s = float(rec_time[-1]) + cfg.engine.move_time_s
    state.holes_drilled += 1
    fx.replace_bit_if_worn(state, eff.bit_wear, rng_bit)
    return log, truth


def run_scenario(cfg: Scenario) -> SimulationResult:
    """Build the rock grid, drill every hole configuration by configuration and collect
    the logs.

    Rows are ordered by equipment configuration (scenario order), drilling order and
    depth. Each configuration has its own clock starting at zero, as if all rigs
    started together.
    """
    if cfg.interaction.model != "simple_v0":
        raise NotImplementedError("the quasi-static engine runs simple_v0 only at this stage")
    seeds = cfg.seeds
    holes = generate_holes(cfg.pattern, cfg.config_ids)
    check_holes_in_grid(holes, cfg.geology.grid)
    grid = build_grid(cfg.geology, _rng(seeds.geology, _STREAM_GEOLOGY))

    operators = list(dict.fromkeys(entry.operator_id for entry in cfg.equipment))
    operator_factors = {
        operator: draw_operator_factors(
            cfg.effects.control_variation.operator_cv, _rng(seeds.operation, _STREAM_OPERATOR, i)
        )
        for i, operator in enumerate(operators)
    }

    logs: list[pd.DataFrame] = []
    truths: list[pd.DataFrame] = []
    for rig_index, entry in enumerate(cfg.equipment):
        rig = make_rig(entry)
        state = RigState()
        if cfg.effects.bit_wear.enabled:
            state.bit_life_m = fx.draw_bit_life_m(
                cfg.effects.bit_wear, _rng(seeds.operation, _STREAM_RIG, rig_index)
            )
        rig_holes = sorted((h for h in holes if h.config_id == rig.id), key=lambda h: h.order)
        for hole in rig_holes:
            log, truth = simulate_hole(
                hole,
                grid,
                rig,
                state,
                cfg,
                HoleRngs.for_hole(seeds, hole.index),
                operator_factors[rig.operator_id],
                cfg.samples_per_record(entry),
            )
            logs.append(log)
            truths.append(truth)

    kinds = {entry.kind for entry in cfg.equipment}
    if logs:
        mwd = pd.concat(logs, ignore_index=True)
        truth_all = pd.concat(truths, ignore_index=True)
    else:
        mwd = pd.DataFrame(columns=mwd_columns(kinds)[1:])
        truth_all = pd.DataFrame(columns=list(TRUTH_COLUMNS[1:]))
    record_id = np.arange(len(mwd), dtype=np.int64)
    mwd.insert(0, "record_id", record_id)
    truth_all.insert(0, "record_id", record_id)
    mwd = mwd.reindex(columns=mwd_columns(kinds))
    return SimulationResult(scenario=cfg, grid=grid, holes=holes, mwd=mwd, truth=truth_all)
