"""Time-domain engine (L1): one hole as a loop over time (docs/ARCHITECTURE.md §5,
docs/PHASE3.md).

- :class:`HolePlan` holds everything that is known before the first step: the rock
  along the hole axis as lists indexed by depth, the openings, the commands by depth.
- :class:`HoleRun` owns the state of a hole and advances it with
  :meth:`HoleRun.advance`. A batch run calls it until the hole is done.
- The physics of one step is :func:`mwd_sim.engine.step.step`; this module adds the
  controller, the logger and the tables of the data contract.

The controller and the logger read measured values only. The engine writes what only
the simulator knows into the truth tables.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from math import cos, inf, pi, radians
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd

from mwd_sim import units
from mwd_sim.config import CommandConfig, Scenario
from mwd_sim.control.modes import ModeController
from mwd_sim.control.state_machine import (
    ANTI_JAM,
    APPROACH,
    END,
    END_STATE,
    FAULT,
    FLUSH_ONLY,
    LIMIT,
    NEW_DEPTH,
    POSITION,
    REENTRY,
    STATES,
    StateMachine,
)
from mwd_sim.drilling.pattern import Hole
from mwd_sim.engine import effects as fx
from mwd_sim.engine import step as st
from mwd_sim.engine.controls import control_names, generate_controls
from mwd_sim.engine.quasi_static import _geology_events, _injected_efficiency, _runs
from mwd_sim.engine.run import PASS_ID, ConfigState, HoleOutput, HoleRngs
from mwd_sim.equipment.rig_config import TIME_DOMAIN_CHANNELS, RigConfig, setting_window
from mwd_sim.geology import joints as jt
from mwd_sim.geology.grid import RockGrid, RockSamples
from mwd_sim.interaction import InteractionModel
from mwd_sim.interaction.energy import se_bin_pa
from mwd_sim.interaction.kernel import PERCUSSIVE, ROTARY
from mwd_sim.interaction.rock_map import RockCoefficients, map_coefficients
from mwd_sim.measurement import channels as ch
from mwd_sim.measurement import quality as q
from mwd_sim.measurement.logger import (
    DepthAggregator,
    DepthTracker,
    IntervalRow,
    RecordGroups,
    RepeatDetector,
    depth_step_limit_m,
)
from mwd_sim.measurement.sensors import (
    FAULT_NAMES,
    FAULT_NONE,
    SampleNoise,
    SampleStage,
    SensorChain,
    quantize,
)
from mwd_sim.mechanics import axial, cuttings, impact, pneumatics, rotation

_NEW_DEPTH = NEW_DEPTH
# States whose samples are not part of the depth log: the bit is not at work in the hole.
_OUT_OF_HOLE = (POSITION, APPROACH, END)

# What the feed does in a step.
MODE_DRIVE, MODE_HOLD = 0, 1

_DEPTH_TOL_M = 1.0e-12
_ATM_PA = float(units.ATM_PA)
# Back pressure that stops a hammer whose inlet pressure is below its table.
_NO_HAMMER_PA = 1.0e12
# What flushes the hole.
FLUSH_WATER, FLUSH_HAMMER_AIR, FLUSH_AIR = 1, 2, 3
_BITS = (int(q.QualityBit.DEPTH_ERROR), int(q.QualityBit.SATURATED),
         int(q.QualityBit.CONTROL_INTERVENTION), int(q.QualityBit.REENTRY))  # fmt: skip

# Accumulators over one sample period.
(
    A_FORCE,
    A_TORQUE,
    A_E_ABS,
    A_ETA_CONTACT,
    A_ENERGY,  # energy at the bit while the bottom advances (J)
    A_ROCK,  # rock broken (m)
    A_TIME,  # time in which the bottom advanced (s)
    A_DP_PERC,
    A_STEPS,  # steps in which the feed drove
    A_U_RETURN,
    A_M_IN,  # cuttings made (kg)
    A_M_OUT,  # cuttings carried out (kg)
) = range(12)
N_ACC = 12
_RPM_PER_RAD_S = 60.0 / (2.0 * pi)
# Derived channels of a sample; the depth log averages them like the measured channels.
DERIVED_MEANS = ("wob_N", "torque_bit_Nm")

# Truth values of a sample that the depth aggregation averages (after the channels) ...
TRUTH_MEANS = (
    "wob_true_N",
    "torque_bit_true_Nm",
    "e_abs_J",
    "eta_contact",
    "eta_transfer",
    "eta_wear",
    "wear_w",
    "dp_hammer_Pa",
    "u_return_m_s",
    "eta_clear",
    "m_cut_kg",
)
# Events that the operator starts.
_OPERATOR_EVENTS = frozenset({"flush_only", "stop", "reentry"})
# ... and events that the logger finds in its own samples.
_LOGGER_EVENTS = frozenset({"depth_jump", "value_frozen"})
# A re-entry sample stays this far inside the depth that the last pass reached.
_REENTRY_TOL_M = 1.0e-6
# ... and sums.
TRUTH_SUMS = ("t_true_s", "rock_length_m", "energy_J")


@dataclass(frozen=True)
class Overlay:
    """A depth range in which a filled joint or a thin layer replaces the rock of the
    grid. The ranges of a hole do not overlap."""

    start_m: float
    end_m: float
    factor: float = 1.0  # strength multiplier of a filled joint
    row: list[float] | None = None  # rock of a thin layer (``step.R_*``)
    truth: dict[str, float] | None = None  # truth values of the layer rock


# Rock values that a filled joint weakens, and those that a thin layer replaces.
_STRENGTH = (st.R_F0, st.R_F_REF, st.R_K_CUT, st.R_S_BREAK, st.R_E_THRESHOLD)
_LAYER = (*_STRENGTH, st.R_ABRASIVITY, st.R_FRACTURE, st.R_DENSITY)


@dataclass(frozen=True)
class HolePlan:
    """What is known about a hole before the first step.

    The hole axis is sampled every ``engine.dz_m`` like in the quasi-static engine
    (same rock samples, same commands for the same seed). The loop reads the lists by
    the index of the hole bottom.
    """

    hole: Hole
    length_m: float
    dz_m: float
    rock: RockSamples
    coefficients: RockCoefficients
    edges_m: list[float]  # n + 1 depths that bound the n pieces
    rows: list[list[float]]  # rock and tool values of each piece (step.R_*)
    p_feed_cmd_pa: list[float]  # feed supply pressure command by piece
    omega_cmd_rad_s: list[float]
    p_perc_cmd_pa: list[float]
    m_eff_kg: list[float]  # mass below the force boundary with the bit in each piece
    eta_transfer: list[float]
    joints: np.ndarray  # rod connections made before each piece
    # Mass and blow transfer by the number of rods in the string; None for a
    # single-pass string, whose values follow the depth (``m_eff_kg``, ``eta_transfer``).
    string_by_count: list[tuple[float, float]] | None
    gaps: list[tuple[float, float, str]]  # openings: start, end, cause
    injected: np.ndarray  # injected tool efficiency by piece
    supply_factor: list[float]  # injected share of the compressor flow by piece
    clearing_factor: list[float]  # injected share of the clearing capacity by piece
    water_head_m: list[float]  # injected head of water in the hole by piece
    # Joints and thin layers, placed analytically (geology/joints.py).
    crossings: list[jt.Crossing] = field(default_factory=list)
    overlays: list[Overlay] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.rows)


def build_plan(
    hole: Hole,
    grid: RockGrid,
    rig: RigConfig,
    model: InteractionModel,
    cfg: Scenario,
    rngs: HoleRngs,
    operator_factors: dict[str, float] | None = None,
) -> HolePlan:
    """Sample the rock and the commands along a hole (array code shared with L0)."""
    eff = cfg.effects
    dz = cfg.engine.dz_m
    n = max(1, round(hole.length_m / dz))
    md = (np.arange(n) + 0.5) * dz
    rock = grid.sample(hole.rock_points(md), md)
    coefficients = map_coefficients(
        rock,
        rig.bit_d_m,
        model.rock_map,  # type: ignore[attr-defined]
        model.unit_coefficients,  # type: ignore[attr-defined]
    )
    fracture = (
        fx.fracture_pr_factor(rock.fracture_index, eff.fracture.pr_gain)
        if eff.fracture.enabled
        else np.ones(n)
    )
    injected = _injected_efficiency(cfg, rig.config_id, md)
    rows = np.column_stack(
        [
            coefficients.f0_n,
            coefficients.f_ref_n,
            coefficients.k_cut_pa,
            coefficients.s_break_pa,
            coefficients.e_threshold_j,
            coefficients.i_abr,
            fracture,
            injected,
            np.array([unit.density_kg_m3 for unit in cfg.geology.units.values()])[rock.unit_id],
        ]
    )

    # Commands by depth: the same arrays, in the same random order, as L0.
    setpoints = {name: rig.control[name] for name in control_names(rig.method, rig.control)}
    commands = generate_controls(setpoints, md, dz, eff, rngs.controls, operator_factors)
    if "feed_force_n" in commands:
        nominal = rig.nominal.feed
        f_cyl = axial.cylinder_force_for_feed_n(
            commands["feed_force_n"], nominal.ratio, nominal.efficiency, nominal.loss_n
        )
        p_feed = axial.supply_pressure_pa(
            f_cyl, nominal.return_pressure_pa, nominal.area_a_m2, nominal.area_b_m2
        )
    else:
        p_feed = commands["feed_pressure_pa"]
    p_perc = commands.get("percussion_pressure_pa", np.zeros(n))

    mech = rig.actual
    string = mech.string
    joints = axial.rod_joints(md, string.first_rod_length_m, string.rod_length_m)
    m_eff = ch.string_mass_kg(mech, 1 + joints, md)
    rod_length = axial.string_length_m(
        1 + joints, string.first_rod_length_m, string.rod_length_m, md
    )
    eta_transfer = (
        np.ones(n)
        if rig.method == "ROTARY"
        else impact.transfer_efficiency(
            rig.method, rod_length, joints, string.attenuation_per_m, string.joint_efficiency
        )
    )
    by_count: list[tuple[float, float]] | None = None
    if string.rod_length_m is not None:
        counts = np.arange(1, int(joints.max()) + 3)
        lengths = axial.string_length_m(counts, string.first_rod_length_m, string.rod_length_m, 0.0)
        masses = ch.string_mass_kg(mech, counts, 0.0)
        etas = (
            np.ones(len(counts))
            if rig.method == "ROTARY"
            else impact.transfer_efficiency(
                rig.method, lengths, counts - 1, string.attenuation_per_m, string.joint_efficiency
            )
        )
        by_count = list(zip(masses.tolist(), np.asarray(etas, dtype=float).tolist(), strict=True))
    gaps: list[tuple[float, float, str]] = []
    if eff.void.enabled:
        gaps = [(a * dz, b * dz, "void") for a, b in _runs(rock.is_void.astype(bool))]
    planes = jt.planes_from_config(cfg.geology.features)
    crossings: list[jt.Crossing] = []
    overlays: list[Overlay] = []
    if planes:
        ends = np.array([0.0, n * dz])
        crossings = jt.hole_crossings(planes, ends, hole.rock_points(ends))
        opened = [
            (c.md_start_m, c.md_end_m, "joint")
            for c in crossings
            if c.plane.effect == jt.OPEN and c.length_m > 0.0
        ]
        gaps = _merge_gaps(gaps + opened)
        overlays = _overlays(crossings, cfg, rig, model)
    return HolePlan(
        hole=hole,
        length_m=n * dz,
        dz_m=dz,
        rock=rock,
        coefficients=coefficients,
        edges_m=[float(k * dz) for k in range(n + 1)],
        rows=rows.tolist(),
        p_feed_cmd_pa=np.asarray(p_feed, dtype=float).tolist(),
        omega_cmd_rad_s=commands["rot_speed_rad_s"].tolist(),
        p_perc_cmd_pa=np.asarray(p_perc, dtype=float).tolist(),
        m_eff_kg=np.asarray(m_eff, dtype=float).tolist(),
        eta_transfer=np.asarray(eta_transfer, dtype=float).tolist(),
        joints=joints,
        string_by_count=by_count,
        gaps=gaps,
        injected=injected,
        supply_factor=_injected(cfg, rig, hole, md, "supply_drop", "factor", 1.0, product=True),
        water_head_m=_injected(cfg, rig, hole, md, "water_head", "head_m", 0.0, product=False),
        clearing_factor=_injected(
            cfg, rig, hole, md, "clearing_capacity", "factor", 1.0, product=True
        ),
        crossings=crossings,
        overlays=overlays,
    )


def _merge_gaps(gaps: list[tuple[float, float, str]]) -> list[tuple[float, float, str]]:
    """Openings by depth; openings that touch or overlap become one."""
    merged: list[tuple[float, float, str]] = []
    for start, end, cause in sorted(gaps):
        if merged and start <= merged[-1][1]:
            first, last, kept = merged[-1]
            merged[-1] = (first, max(last, end), kept)
        else:
            merged.append((start, end, cause))
    return merged


def _overlays(
    crossings: list[jt.Crossing], cfg: Scenario, rig: RigConfig, model: InteractionModel
) -> list[Overlay]:
    """Depth ranges of the filled joints and thin layers that a hole crosses. Where
    two overlap, the one defined later in the scenario holds."""
    active = [
        c for c in crossings if c.plane.effect in (jt.FILLED, jt.THIN_LAYER) and c.length_m > 0.0
    ]
    if not active:
        return []
    layers: dict[str, tuple[list[float], dict[str, float]]] = {}
    bounds = sorted({b for c in active for b in (c.md_start_m, c.md_end_m)})
    out: list[Overlay] = []
    for start, end in zip(bounds, bounds[1:], strict=False):
        covering = [c for c in active if c.md_start_m <= start and end <= c.md_end_m]
        if not covering:
            continue
        plane = max(covering, key=lambda c: c.plane.joint_id).plane
        if plane.effect == jt.FILLED:
            out.append(Overlay(start, end, factor=plane.strength_factor))
        else:
            assert plane.unit is not None
            if plane.unit not in layers:
                layers[plane.unit] = _layer_rock(plane.unit, cfg, rig, model)
            row, truth = layers[plane.unit]
            out.append(Overlay(start, end, row=row, truth=truth))
    return out


def _layer_rock(
    unit_name: str, cfg: Scenario, rig: RigConfig, model: InteractionModel
) -> tuple[list[float], dict[str, float]]:
    """Rock row and truth values of a rock unit at its mean strength (a thin layer)."""
    unit_id = list(cfg.geology.units).index(unit_name)
    unit = cfg.geology.units[unit_name]
    rock = RockSamples(
        md_m=np.zeros(1),
        unit_id=np.array([unit_id]),
        ucs_pa=np.array([float(units.mpa_to_pa(unit.ucs_mean_mpa))]),
        abrasivity=np.array([unit.abrasivity]),
        fracture_index=np.array([unit.fracture_index]),
        is_void=np.zeros(1, dtype=bool),
    )
    coef = map_coefficients(
        rock,
        rig.bit_d_m,
        model.rock_map,  # type: ignore[attr-defined]
        model.unit_coefficients,  # type: ignore[attr-defined]
    )
    eff = cfg.effects
    fracture = (
        float(fx.fracture_pr_factor(rock.fracture_index, eff.fracture.pr_gain)[0])
        if eff.fracture.enabled
        else 1.0
    )
    row = [0.0] * st.N_ROCK
    row[st.R_F0] = float(coef.f0_n[0])
    row[st.R_F_REF] = float(coef.f_ref_n[0])
    row[st.R_K_CUT] = float(coef.k_cut_pa[0])
    row[st.R_S_BREAK] = float(coef.s_break_pa[0])
    row[st.R_E_THRESHOLD] = float(coef.e_threshold_j[0])
    row[st.R_ABRASIVITY] = float(coef.i_abr[0])
    row[st.R_FRACTURE] = fracture
    row[st.R_EFFICIENCY] = 1.0  # the injected tool efficiency stays that of the depth
    row[st.R_DENSITY] = unit.density_kg_m3
    truth = {
        "unit_id": float(unit_id),
        "ucs_pa": float(rock.ucs_pa[0]),
        "abrasivity": unit.abrasivity,
        "fracture_index": unit.fracture_index,
        "f0_n": row[st.R_F0],
        "k_cut_pa": row[st.R_K_CUT],
        "s_break_pa": row[st.R_S_BREAK],
        "e_threshold_j": row[st.R_E_THRESHOLD],
    }
    return row, truth


def _injected(
    cfg: Scenario,
    rig: RigConfig,
    hole: Hole,
    md: np.ndarray,
    kind: str,
    field_name: str,
    start: float,
    *,
    product: bool,
) -> list[float]:
    """Value of one kind of injection by piece: factors multiply, the others add."""
    values = np.full(len(md), start)
    for injection in cfg.effects.injections:
        if injection.type != kind or not injection.applies(rig.config_id, hole.hole_id):  # type: ignore[union-attr]
            continue
        inside = (md >= injection.from_md_m) & (md < injection.to_md_m)
        amount = getattr(injection, field_name)
        values = np.where(inside, values * amount if product else values + amount, values)
    return values.tolist()


def hole_constants(
    rig: RigConfig, model: InteractionModel, cfg: Scenario, hole: Hole
) -> list[float]:
    """Constants of :func:`mwd_sim.engine.step.step` for one hole (``step.C_*``)."""
    mech, dyn = rig.actual, rig.actual_dyn
    assert dyn is not None
    feed = mech.feed
    c = [0.0] * st.N_CONST
    c[st.C_DT] = cfg.engine.dt_s
    c[st.C_MASS] = dyn.moving_mass_kg
    c[st.C_STIFFNESS] = dyn.contact_stiffness_n_per_m
    c[st.C_DAMPING] = axial.contact_damping_n_s_per_m(
        dyn.contact_stiffness_n_per_m, dyn.contact_damping_ratio, dyn.moving_mass_kg
    )
    c[st.C_AREA] = rig.bit_area_m2
    c[st.C_BIT_D] = rig.bit_d_m
    c[st.C_GRAVITY] = 0.0 if feed.includes_weight else units.G_M_S2 * cos(radians(hole.theta_deg))
    c[st.C_DRAG] = mech.string.drag_n
    c[st.C_AREA_A] = feed.area_a_m2
    c[st.C_AREA_B] = feed.area_b_m2
    c[st.C_RATIO_EFF] = feed.ratio * feed.efficiency
    c[st.C_LOSS] = feed.loss_n
    c[st.C_P_RETURN] = feed.return_pressure_pa
    config = model.config  # type: ignore[attr-defined]
    if rig.method == "ROTARY":
        c[st.C_KIND] = ROTARY
        c[st.C_D0] = config.d0_m
        c[st.C_EXP_A] = config.a
        c[st.C_SAT_B] = config.b
        c[st.C_MU] = config.mu_roll
    else:
        spec = mech.impact
        assert spec is not None
        c[st.C_KIND] = PERCUSSIVE
        c[st.C_MU] = config.mu_perc
        c[st.C_E_RATED] = spec.energy_rated_j
        c[st.C_F_RATED] = spec.freq_rated_hz
        c[st.C_P_RATED] = spec.pressure_rated_pa
        c[st.C_ETA_MAX] = spec.contact_eta_max
        c[st.C_F_CONTACT_REF] = spec.contact_force_ref_n
        c[st.C_S_OPT] = config.s_opt_frac * rig.bit_d_m if config.g_index else 0.0
        c[st.C_SIGMA_S] = config.sigma_s_frac * rig.bit_d_m
    wear = mech.wear
    c[st.C_WEAR_RATE] = wear.k_w / wear.e_ref_j if cfg.effects.bit_wear.enabled else 0.0
    c[st.C_K_ETA] = wear.k_eta
    # Drives (eqs. H5 to H7). The percussion pressure follows its command like the feed.
    c[st.C_LAG_FEED] = rotation.lag_factor(cfg.engine.dt_s, dyn.feed_tau_s)
    c[st.C_LAG_PERC] = c[st.C_LAG_FEED]
    c[st.C_K_HEAD] = drive_gain_nm_s(rig)
    c[st.C_INERTIA] = dyn.rot_inertia_kgm2
    c[st.C_ROT_DAMPING] = dyn.rot_damping_nms
    c[st.C_T_IDLE] = dyn.idle_torque_nm
    c[st.C_TAU_WALL] = dyn.wall_torque_nm_per_m
    limits = rig.limits
    limited = cfg.effects.limits.enabled
    c[st.C_T_MAX] = limits.torque_max_nm.value if limited and limits.torque_max_nm else inf
    c[st.C_P_ROT_MAX] = limits.rot_power_max_w.value if limited and limits.rot_power_max_w else inf
    # Cuttings (eqs. C1 to C3, C8); M_ref = 0 switches them off.
    c[st.C_M_REF] = dyn.cut_m_ref_kg if cfg.effects.cuttings.enabled else 0.0
    c[st.C_CUT_TAU] = dyn.cut_tau_s
    c[st.C_CUT_DECAY] = cuttings.decay_factor(cfg.engine.dt_s, dyn.cut_tau_s)
    c[st.C_T_DEBRIS] = dyn.cut_torque_nm
    return c


def drive_gain_nm_s(rig: RigConfig) -> float:
    """``K_h`` of eq. H7 from the actual drive: the reference torque is the torque limit
    of the configuration, the reference speed its speed limit or else its set speed."""
    dyn, limits = rig.actual_dyn, rig.limits
    assert dyn is not None and limits.torque_max_nm is not None
    speed = limits.rot_speed_max_rad_s
    omega_ref = speed.value if speed is not None else rig.control["rot_speed_rad_s"]
    return rotation.droop_gain_nm_s(limits.torque_max_nm.value, dyn.rot_eff_vol, omega_ref)


def measured_channels(rig: RigConfig) -> tuple[str, ...]:
    """Channels that a method records in the time-domain engine, in the order of the
    sensor chain."""
    return TIME_DOMAIN_CHANNELS[rig.method]


@dataclass
class _Event:
    """An event of the controller or the logger that is still open."""

    kind: str
    t_start_s: float
    md_start_m: float
    result: str = ""


@dataclass
class HoleTotals:
    """What a finished hole keeps for tests and reports."""

    steps: int = 0
    time_s: float = 0.0
    energy_j: float = 0.0  # energy at the bit while the bottom advanced
    rock_length_m: float = 0.0
    bottom_true_m: float = 0.0
    force_max_n: float = 0.0
    cuttings_in_kg: float = 0.0  # cuttings made
    cuttings_out_kg: float = 0.0  # cuttings carried out
    cuttings_left_kg: float = 0.0  # cuttings in the hole at its end
    extra: dict[str, float] = field(default_factory=dict)


class HoleRun:
    """One hole in the time domain. Call :meth:`advance` until :attr:`done`."""

    def __init__(
        self,
        plan: HolePlan,
        rig: RigConfig,
        model: InteractionModel,
        state: ConfigState,
        cfg: Scenario,
        rngs: HoleRngs,
        on_sample: Callable[[dict[str, Any]], None] | None = None,
        on_interval: Callable[[IntervalRow], None] | None = None,
    ) -> None:
        dyn = rig.actual_dyn
        if dyn is None or rig.logger.time_rate_hz is None:
            raise ValueError(f"equipment '{rig.config_id}' is not resolved for the time domain")
        self.plan, self.rig, self.cfg, self.config_state = plan, rig, cfg, state
        self.hole = plan.hole
        self.rngs = rngs
        self.on_sample = on_sample
        eng, eff = cfg.engine, cfg.effects
        self.dt = eng.dt_s
        self.t0 = state.clock_s
        self.n_control = round(eng.control_dt_s / eng.dt_s)
        self.n_sample = round(1.0 / (rig.logger.time_rate_hz * eng.dt_s))
        self.period_s = self.n_sample * self.dt
        self.max_steps = int(eng.max_hole_time_s / eng.dt_s)
        self.percussive = rig.method != "ROTARY"

        # Physics.
        self._c = hole_constants(rig, model, cfg, plan.hole)
        self._s = [0.0] * st.N_STATE
        self._s[st.S_X] = -rig.tuning["approach_distance_m"]
        self._s[st.S_V] = dyn.approach_speed_m_s
        self._s[st.S_WEAR] = state.wear_w
        self._u = [0.0] * st.N_INPUT
        self._o = [0.0] * st.N_OUTPUT
        self._o[st.O_ETA_CLEAR] = 1.0
        self._o[st.O_ETA_WEAR] = float(np.exp(-rig.actual.wear.k_eta * state.wear_w))
        self._acc = [0.0] * N_ACC
        self._piece = 0
        self._gap = 0
        self._overlay = 0  # the overlay that holds the bottom, or the next one
        self._in_flight: tuple[float, float, str] | None = None
        self.rod_count = 1
        self._v_feed_max = rig.limits.feed_speed_max_m_s
        self._v_approach = dyn.approach_speed_m_s
        self._limits = eff.limits.enabled
        self._load_piece()
        self._idle_nominal_nm = rig.nominal_dyn.idle_torque_nm  # type: ignore[union-attr]

        # Controller (control/): modes and state machine. They read the sensor chains.
        self.state = APPROACH
        self.mode = MODE_DRIVE
        self.pass_id = PASS_ID
        self.done = False
        self.end_reason = "planned_depth"
        self._open: dict[str, _Event] = {}
        self._events: list[dict[str, Any]] = []
        self._truth_events: list[dict[str, Any]] = []
        self._cmd = 0  # piece that the commands are read from
        self._ending = False
        # Inputs while the hole runs (docs/PHASE4.md, design 5): commands by time, the
        # settings of the operator (None follows the plan) and changes of the mode.
        self._commands: list[tuple[int, CommandConfig]] = []
        self._command_i = 0
        self.command_log: list[dict[str, Any]] = []
        self.on_command: Callable[[dict[str, Any]], None] | None = None
        self._set_feed: float | None = None
        self._set_omega: float | None = None
        self._set_perc: float | None = None
        self._window = setting_window(rig)
        self._mode_changes: list[tuple[int, str]] = []
        # Operating script of this hole, by depth; the same input as manual control.
        self._actions = sorted(
            (
                action
                for action in cfg.operation.actions
                if action.applies(rig.config_id, plan.hole.hole_id)
            ),
            key=lambda action: action.at_md_m,
        )
        self._action_i = 0
        self._v_retract = dyn.retract_speed_m_s
        self._top_hammer = rig.method == "TH"
        self._hold_move = False  # a retract starts with the next sample
        self._md_last = 0.0  # bit depth at the end of the last re-entry sample
        self._pass_bottom = 0.0  # bottom_m when the pass started
        # Injected faults of the measurement, by depth; one of a kind at a time.
        injections = [
            injection
            for injection in eff.injections
            if injection.type in ("sensor_frozen", "depth_jump")
            and injection.applies(rig.config_id, plan.hole.hole_id)  # type: ignore[union-attr]
        ]
        injections.sort(key=lambda injection: injection.at_md_m)  # type: ignore[union-attr]
        self._freezes = [i for i in injections if i.type == "sensor_frozen"]
        self._jumps = [i for i in injections if i.type == "depth_jump"]
        self._freeze_i = self._jump_i = 0
        self._freeze_end = self._jump_end = -1  # step at which the open fault ends
        self._fault_md = [0.0, 0.0]  # hole bottom at which the open faults started
        self._md_jump = 0.0
        self._depth_error = False
        tuning, limits, nominal = rig.tuning, rig.limits, rig.nominal
        control_dt = self.n_control * self.dt
        limited = eff.limits.enabled
        string = rig.actual.string
        torque_max = limits.torque_max_nm.value if limited and limits.torque_max_nm else inf
        self.sm = StateMachine(
            tuning,
            control_dt,
            length_m=plan.length_m,
            resolution_m=rig.sensors["md_m"].resolution,
            collar_m=eff.collar.length_m if eff.collar.enabled else 0.0,
            first_rod_m=string.first_rod_length_m,
            rod_m=string.rod_length_m,
            rod_change_s=eff.rod_change.time_s if eff.rod_change.enabled else None,
            dp_rot_limit_pa=torque_max / nominal.rotation.torque_per_pa,
            torque_per_pa=nominal.rotation.torque_per_pa,
            power_limit_w=limits.rot_power_max_w.value
            if limited and limits.rot_power_max_w
            else inf,
            feed_speed_max_m_s=rig.limits.feed_speed_max_m_s if limited else inf,
            on_open=self._open_event,
            on_close=self._close_event,
            on_end=self._end,
        )
        feed_max = perc_max = omega_max = inf
        if limited:
            if limits.feed_force_max_n is not None:
                feed = nominal.feed
                feed_max = float(
                    axial.supply_pressure_pa(
                        axial.cylinder_force_for_feed_n(
                            limits.feed_force_max_n.value, feed.ratio, feed.efficiency, feed.loss_n
                        ),
                        feed.return_pressure_pa,
                        feed.area_a_m2,
                        feed.area_b_m2,
                    )
                )
            if limits.impact_pressure_max_pa is not None:
                perc_max = limits.impact_pressure_max_pa.value
            if limits.rot_speed_max_rad_s is not None:
                # The flow command that holds the speed limit under load (eq. H7).
                omega_max = limits.rot_speed_max_rad_s.value / rig.nominal_dyn.rot_eff_vol  # type: ignore[union-attr]
        self.modes = ModeController(
            rig.entry.control.mode,  # type: ignore[union-attr]
            self.percussive,
            tuning,
            control_dt,
            rop_target_m_s=rig.control.get("rop_m_s"),
            rot_pressure_ref_pa=rig.control.get("rot_pressure_pa"),
            feed_max_pa=feed_max,
            perc_max_pa=perc_max,
            omega_max_rad_s=omega_max,
        )

        # Sensors (eq. L2): every channel of the method has a chain, whether the logger
        # records it or not; the controller reads the chains.
        self.chain_names = measured_channels(rig)
        specs = [rig.sensors[name] for name in self.chain_names]
        self.chain = SensorChain(
            [spec.gain for spec in specs],
            [spec.offset for spec in specs],
            [spec.tau_s for spec in specs],
            [spec.delay_s for spec in specs],
            self.dt,
        )
        noise_cfg = eff.sensor_noise
        self.stage = SampleStage(
            [spec.range[0] for spec in specs],
            [spec.range[1] for spec in specs],
            [spec.resolution for spec in specs],
            [noise_cfg.noise_cv if spec.noise_cv is None else spec.noise_cv for spec in specs],
            noise_cfg,
            SampleNoise(rngs.sensor, len(specs), noise_cfg) if noise_cfg.enabled else None,
        )
        n_chain = len(specs)
        self._tv = [0.0] * n_chain  # true values of the channels in one step
        self._means = [0.0] * n_chain
        self._scale = [1.0] * n_chain
        self._ix = {name: i for i, name in enumerate(self.chain_names)}
        for injection in self._freezes:
            if injection.channel not in self._ix:  # type: ignore[union-attr]
                raise ValueError(
                    f"effects.injections: channel '{injection.channel}' of a sensor_frozen "  # type: ignore[union-attr]
                    f"injection is not a channel of configuration '{rig.config_id}' "
                    f"({', '.join(self.chain_names)})"
                )
        # Torque noise grows in fractured rock, as in the quasi-static engine.
        self._rot_noise_gain = eff.fracture.noise_gain if eff.fracture.enabled else 0.0
        self._fracture_index = plan.rock.fracture_index.tolist()
        self._faults: dict[int, list[Any]] = {}  # open random faults by channel
        drive = rig.actual.rotation
        self._per_torque_pa = 1.0 / drive.torque_per_pa
        self._p_feed_b = self._p_rot_out = 0.0
        self._extra = {"TH": 1, "DTH": 2}.get(rig.method, 0)

        # Flushing (eqs. D1 to D9): hammer air, air through the bit, or water.
        self._flush_kind = {"TH": FLUSH_WATER, "DTH": FLUSH_HAMMER_AIR}.get(rig.method, FLUSH_AIR)
        self._annulus_m2 = pneumatics.annulus_area_m2(rig.bit_d_m, rig.actual.string.pipe_od_m)
        self._air_supply = dyn.air_compressor_flow_m3_s
        self._air_line = dyn.air_line_loss_pa
        self._air_other = dyn.air_leak_m3_s + dyn.air_bypass_m3_s
        self._air_leak, self._air_bypass = dyn.air_leak_m3_s, dyn.air_bypass_m3_s
        self._air_table = hammer_table(rig)
        self._k_nozzle = (
            dyn.air_nozzle_loss_pa / self._air_supply**2 if self._air_supply > 0.0 else 0.0
        )
        self._water = (dyn.water_flow_m3_s, dyn.water_pressure_pa)
        self._air_key = (-1.0, -1.0)  # set pressure and supply of the cached operating point
        self._air_point = (0.0, 0.0, pneumatics.OK)
        self._air_status = pneumatics.OK
        self._flow_p = self._flow_q = 0.0  # true values of the flushing channels
        self._u_return = 0.0
        self._short_from: float | None = None  # depth at which the air ran short
        set_pa = rig.control.get("percussion_pressure_pa", 0.0)
        self._u_return_ref = self._flush(True, set_pa, 1.0, 0.0, dry_run=True)
        self._cuttings = eff.cuttings.enabled
        self._capacity_ref = dyn.cut_capacity_kg_s

        # Logger.
        self.channels = rig.installed
        self._logged = [self._ix[name] for name in self.channels]
        self._derive = _Deriver(rig, plan.hole.theta_deg)
        # The logger's rule for a frozen channel only looks at channels with noise.
        self._repeat = RepeatDetector(
            [
                (noise_cfg.noise_cv if specs[i].noise_cv is None else specs[i].noise_cv)
                if noise_cfg.enabled
                else 0.0
                for i in self._logged
            ],
            [specs[i].resolution for i in self._logged],
            round(tuning["frozen_samples"]),
        )
        resolution = rig.sensors["md_m"].resolution
        self._md_resolution = resolution
        self.tracker = DepthTracker(
            depth_step_limit_m(self._v_feed_max, self.period_s, resolution), resolution
        )
        self.aggregator = DepthAggregator(
            rig.logger.depth_interval_m,
            plan.length_m,
            n_channels=len(self.channels) + len(DERIVED_MEANS) + len(TRUTH_MEANS),
            n_work=len(ch.WORK_COLUMNS),
            n_states=len(STATES),
            n_truth=len(TRUTH_SUMS),
            bits=_BITS,
            on_interval=on_interval,
            n_counted=len(self.channels),
        )
        # The rate that the controller reads: advance of bottom_m over a time window.
        n_window = max(1, round(tuning["rop_window_s"] / self.period_s))
        self._ring = [0.0] * n_window
        self._ring_i = 0
        self._window_s = n_window * self.period_s
        self._rop_meas = 0.0
        self._steady_samples = 0  # samples since the state machine last regulated
        # New depth could be made in the sample that is open: a state that makes new
        # depth held in one of its controller periods.
        self._made_depth = False
        self._end_steps = 0  # steps of the last sample before the hole ended
        self._acc_end: list[float] = []
        self._i = 0
        self._last_advance_i = -(10**9)
        self._hold_steps = round(rig.tuning["valid_hold_s"] / self.dt)
        self._samples: list[tuple[Any, ...]] = []
        self._sample_truth: list[tuple[Any, ...]] = []
        self.totals = HoleTotals()
        self._control()
        # The approach is a prescribed move: the drives start at their commands.
        self._s[st.S_P_FEED] = self._u[st.U_P_FEED]
        self._s[st.S_P_PERC] = self._u[st.U_P_PERC]
        self._s[st.S_OMEGA] = self._u[st.U_OMEGA]
        self._true_values()
        self.chain.prime(self._tv)
        for command in cfg.operation.commands:
            if command.hole_id == self.hole.hole_id:
                self.submit(command)

    # ------------------------------------------------------------------ physics

    def _load_piece(self) -> None:
        """Rock, string and stop depth for the piece that holds the hole bottom."""
        plan, k = self.plan, self._piece
        row = plan.rows[k]
        bound = float("inf")
        if self._overlay < len(plan.overlays):
            overlay = plan.overlays[self._overlay]
            if self._s[st.S_H] >= overlay.start_m - _DEPTH_TOL_M:
                row = list(row)
                if overlay.row is not None:  # a thin layer: the rock of its unit
                    for j in _LAYER:
                        row[j] = overlay.row[j]
                else:  # a filled joint: weaker rock
                    for j in _STRENGTH:
                        row[j] *= overlay.factor
                bound = overlay.end_m
            else:
                bound = overlay.start_m
        self._r = row
        by_count = plan.string_by_count
        if by_count is None:
            self._u[st.U_M_EFF] = plan.m_eff_kg[k]
            self._u[st.U_ETA_TRANSFER] = plan.eta_transfer[k]
        else:  # the string changes when the controller adds a rod
            self._u[st.U_M_EFF], self._u[st.U_ETA_TRANSFER] = by_count[
                min(self.rod_count, len(by_count)) - 1
            ]
        edge = plan.edges_m[k + 1] if k + 1 < plan.n else float("inf")
        self._edge_m = min(edge, bound)
        gaps = plan.gaps
        self._gap_m = gaps[self._gap][0] if self._gap < len(gaps) else float("inf")
        # The bottom stops at an opening and at the edge of a joint or thin layer for
        # the rest of the step, so that these depths do not depend on the step.
        self._u[st.U_H_STOP] = min(self._gap_m, plan.length_m, bound)

    def _move_bottom(self) -> None:
        """Bring the piece pointer up to the hole bottom; at the start of an opening
        the bottom moves to its end (docs/PHASE3.md, design 3, step 3)."""
        plan, s = self.plan, self._s
        if s[st.S_H] >= self._gap_m - _DEPTH_TOL_M:
            start, end, cause = plan.gaps[self._gap]
            s[st.S_H] = min(end, plan.length_m)
            self._gap += 1
            self._in_flight = (start, end, cause)
            self._truth_events.append(
                {"md_start_m": start, "md_end_m": end, "type": "contact_loss", "cause": cause}
            )
        h = s[st.S_H]
        overlays = plan.overlays
        while self._overlay < len(overlays) and h >= overlays[self._overlay].end_m - _DEPTH_TOL_M:
            self._overlay += 1
        k = self._piece
        edges, last = plan.edges_m, plan.n - 1
        while k < last and h >= edges[k + 1] - _DEPTH_TOL_M:
            k += 1
        self._piece = k
        self._load_piece()

    def advance(self, until_t_s: float) -> bool:
        """Run the hole up to a time on the clock of its configuration. Returns True
        when the hole is done."""
        if self.done:
            return True
        dt = self.dt
        n_until = int((until_t_s - self.t0) / dt + 1e-9)
        s, u, c, o, acc = self._s, self._u, self._c, self._o, self._acc
        n_control, n_sample = self.n_control, self.n_sample
        step, idle_step = st.step, st.idle_step
        tv, chain_step, extra = self._tv, self.chain.step, self._extra
        per_torque_pa = self._per_torque_pa
        p_feed_b, p_rot_out = self._p_feed_b, self._p_rot_out
        flow_p, flow_q, u_return = self._flow_p, self._flow_q, self._u_return
        air_offset = self._air_line + _ATM_PA
        i = self._i
        mode = self.mode
        while i < n_until:
            if i % n_control == 0:
                self._i = i
                self._control()
                mode = self.mode
                p_feed_b, p_rot_out = self._p_feed_b, self._p_rot_out
                flow_p, flow_q, u_return = self._flow_p, self._flow_q, self._u_return
            if mode == MODE_DRIVE:
                if s[2] >= self._edge_m or s[2] >= self._gap_m - _DEPTH_TOL_M:
                    self._move_bottom()
                step(s, u, self._r, c, o)
                force = o[0]
                rate = o[1]
                acc[A_FORCE] += force
                acc[A_TORQUE] += o[2]
                acc[A_E_ABS] += o[3]
                acc[A_ETA_CONTACT] += o[4]
                acc[A_DP_PERC] += o[12]
                acc[A_U_RETURN] += u_return
                acc[A_M_IN] += o[14]
                acc[A_M_OUT] += o[15]
                acc[A_STEPS] += 1.0
                if rate > 0.0:
                    acc[A_ENERGY] += o[8] * dt
                    acc[A_ROCK] += rate * dt
                    acc[A_TIME] += dt
                if self._in_flight is not None and force > 0.0:
                    self._regain()
            else:  # the feed does not drive: the bottom stays
                idle_step(s, u, c, o)
                acc[A_M_OUT] += o[15]
            # True values of the channels (inverse of eqs. A1 and H1 with the actual
            # mechanism), then one step of the sensor chains.
            tv[0] = o[6]
            tv[1] = p_feed_b
            tv[2] = p_rot_out + o[10] * per_torque_pa
            tv[3] = p_rot_out
            tv[4] = s[5] * _RPM_PER_RAD_S
            if extra == 1:
                tv[5] = s[7]
                tv[6] = o[5]
                tv[7] = flow_p
                tv[8] = flow_q
            elif extra == 2:
                # Supply air at the surface, stored as an absolute pressure (eq. D1).
                tv[5] = s[7] + air_offset
                tv[6] = flow_q
            else:
                tv[5] = flow_p
                tv[6] = flow_q
            chain_step(tv)
            i += 1
            if i % n_sample == 0:
                self._i = i
                self._close_sample()
                if self._ending or i >= self.max_steps:
                    self._finish(i)
                    break
        self._i = i
        return self.done

    def run(self) -> None:
        """Run until the hole is done."""
        while not self.done:
            self.advance(self.t0 + (self._i + 200_000) * self.dt)

    def _regain(self) -> None:
        start, end, cause = self._in_flight  # type: ignore[misc]
        h = self._s[st.S_H]
        self._truth_events.append(
            {"md_start_m": h, "md_end_m": h, "type": "contact_regain", "cause": cause}
        )
        self._in_flight = None

    # --------------------------------------------------------------- controller

    @property
    def t_s(self) -> float:
        """Time on the clock of the configuration."""
        return self.t0 + self._i * self.dt

    def _open_event(
        self,
        kind: str,
        key: str | None = None,
        t_s: float | None = None,
        md_m: float | None = None,
    ) -> None:
        """Open an event. ``key`` tells events of one kind apart (one per channel)."""
        self._open[key or kind] = _Event(
            kind,
            self.t_s if t_s is None else t_s,
            self._bottom_now() if md_m is None else md_m,
        )

    def _close_event(self, key: str, result: str = "") -> None:
        event = self._open.pop(key, None)
        if event is None:
            return
        self._add_event(
            event.kind, event.t_start_s, self.t_s, event.md_start_m, self._bottom_now(), result
        )

    def _add_event(
        self, kind: str, t_start: float, t_end: float, md_start: float, md_end: float, result: str
    ) -> None:
        self._events.append(
            {
                "hole_id": self.hole.hole_id,
                "pass_id": self.pass_id,
                "t_start_s": t_start,
                "t_end_s": t_end,
                "md_start_m": md_start,
                "md_end_m": md_end,
                "type": kind,
                "source": "operator"
                if kind in _OPERATOR_EVENTS
                else "logger"
                if kind in _LOGGER_EVENTS
                else "controller",
                "result": result,
            }
        )

    def command(self, kind: str, duration_s: float = 0.0, reason: str = "") -> bool:
        """A command of the operating script by depth (``flush_only``, ``stop``,
        ``reenter``, ``abort``), taken now. Returns False if the hole is not in a
        state that takes it. Inputs by time come through :meth:`submit`."""
        return self.sm.request(kind, duration_s, reason)

    def submit(self, command: CommandConfig) -> None:
        """Queue an input of the operator: a command, new settings or another mode
        (docs/PHASE4.md, design 5). The scenario and manual control both come this way.

        ``command.t_s`` counts from the start of the hole; the input takes effect at
        the first controller period at or after it, after the inputs that were queued
        before it for the same period.
        """
        step = int(np.ceil(command.t_s / self.dt - 1e-6))
        if step < self._i:
            raise ValueError(
                f"a command at t_s {command.t_s:g} is in the past of hole "
                f"{self.hole.hole_id} ({self._i * self.dt:g} s)"
            )
        queue = self._commands
        j = len(queue)
        while j > self._command_i and queue[j - 1][0] > step:
            j -= 1
        queue.insert(j, (step, command))

    @property
    def commands(self) -> list[CommandConfig]:
        """The inputs of this hole in the order in which they are applied."""
        return [command for _, command in self._commands]

    @property
    def hole_time_s(self) -> float:
        """Time since the hole started."""
        return self._i * self.dt

    @property
    def settings(self) -> dict[str, Any]:
        """What the operator has set: the mode and the settings (None follows the
        plan). Commands, not measurements."""
        return {
            "mode": self.modes.mode,
            "feed_pressure_pa": self._set_feed,
            "omega_rad_s": self._set_omega,
            "percussion_pressure_pa": self._set_perc,
        }

    @property
    def planned_settings(self) -> dict[str, float]:
        """The planned commands where the hole is now. They hold for the settings that
        the operator has not set (:attr:`settings`). Commands, not measurements."""
        plan, k = self.plan, min(self._piece, self.plan.n - 1)
        return {
            "feed_pressure_pa": plan.p_feed_cmd_pa[k],
            "omega_rad_s": plan.omega_cmd_rad_s[k],
            "percussion_pressure_pa": plan.p_perc_cmd_pa[k],
        }

    @property
    def events(self) -> list[dict[str, Any]]:
        """The events that have ended so far, as rows of the event table."""
        return self._events

    @property
    def open_events(self) -> list[dict[str, Any]]:
        """The events of the controller and the logger that are still going on."""
        return [
            {"type": event.kind, "t_start_s": event.t_start_s, "md_start_m": event.md_start_m}
            for event in self._open.values()
        ]

    @property
    def bottom_true_m(self) -> float:
        """Where the hole bottom is. Truth: not for the controller or the logger."""
        return float(self._s[st.S_H])

    def interval_values(self, row: IntervalRow) -> dict[str, Any]:
        """A closed row of the depth log as the logger has it at that moment: bounds,
        new length, valid time, channel means, penetration rate and quality word.
        Measured values only. The table of the finished hole comes from :meth:`output`."""
        from_md, to_md = self.aggregator.bounds(row.index)
        return {
            "hole_id": self.hole.hole_id,
            "pass_id": row.pass_id,
            "from_md_m": from_md,
            "to_md_m": to_md,
            "new_length_m": row.new_length_m,
            "t_valid_s": row.t_valid_s,
            **{name: row.channel_mean(i) for i, name in enumerate(self.channels)},
            "rop_m_s": row.new_length_m / row.t_valid_s if row.t_valid_s > 0 else 0.0,
            "quality": row.quality,
        }

    def _apply_commands(self) -> bool:
        """Apply the inputs that are due. Returns True if one of them moved the state
        machine, which then has had its step of this period."""
        moved = False
        queue = self._commands
        while self._command_i < len(queue) and queue[self._command_i][0] <= self._i:
            command = queue[self._command_i][1]
            self._command_i += 1
            taken, note = self._apply(command)
            moved = moved or (taken and command.type not in ("set", "mode"))
            self._log_command(command, taken, note)
        return moved

    def _apply(self, command: CommandConfig) -> tuple[bool, str]:
        sm, kind, values = self.sm, command.type, command.values()
        if sm.ended:
            return False, "the hole has ended"
        if kind == "set":
            cut = {}
            for name in ("feed_pressure_pa", "omega_rad_s", "percussion_pressure_pa"):
                if name not in values:
                    continue
                if name not in self._window:
                    return False, f"{name} is not a setting of method {self.rig.method}"
                low, high = self._window[name]
                cut[name] = min(max(values[name], low), high)
            self._set_feed = cut.get("feed_pressure_pa", self._set_feed)
            self._set_omega = cut.get("omega_rad_s", self._set_omega)
            self._set_perc = cut.get("percussion_pressure_pa", self._set_perc)
            limited = sorted(name for name in cut if cut[name] != values[name])
            return True, f"cut to the operating limits: {', '.join(limited)}" if limited else ""
        if kind == "mode":
            modes = self.modes
            before = (modes.rop_target_m_s, modes.rot_pressure_ref_pa)
            modes.rop_target_m_s = values.get("rop_m_s", modes.rop_target_m_s)
            modes.rot_pressure_ref_pa = values.get("rot_pressure_pa", modes.rot_pressure_ref_pa)
            try:
                modes.switch(command.mode)  # type: ignore[arg-type]
            except ValueError as error:
                modes.rop_target_m_s, modes.rot_pressure_ref_pa = before
                return False, str(error)
            self._mode_changes.append((len(self._samples), modes.mode))
            return True, ""
        if kind == "abort":
            return sm.abort(command.reason or "stopped"), ""
        if sm.request(kind, values.get("duration_s", 0.0), ""):
            return True, ""
        return False, f"not taken in state {STATES[sm.state]}"

    def _log_command(self, command: CommandConfig, taken: bool, note: str) -> None:
        entry = {
            "hole_id": self.hole.hole_id,
            "t_s": command.t_s,
            "type": command.type,
            "taken": taken,
            "note": note,
        }
        self.command_log.append(entry)
        if self.on_command is not None:
            self.on_command(entry)

    def _md_read(self) -> float:
        """Reading of the depth sensor: the bit position on the grid of its resolution,
        plus an injected jump."""
        return quantize(self._s[st.S_X] + self._md_jump, self._md_resolution)

    def _bottom_now(self) -> float:
        """Depth that the controller reads between two samples: the depth sensor now,
        less the offset that the logger found, and never further from ``bottom_m`` of
        the logger than the bit can travel in one sample."""
        tracker = self.tracker
        bottom = tracker.bottom_m
        if not _NEW_DEPTH[self.state]:
            return bottom
        depth = self._md_read() - tracker.offset_m
        if depth <= bottom:
            return bottom
        return min(depth, bottom + tracker.step_limit_m)

    def _control(self) -> None:
        """One controller period: the state machine, then the control loops, then the
        commands. Everything is read from the sensor chains and the logger."""
        plan, u, sm, modes = self.plan, self._u, self.sm, self.modes
        if self._freezes or self._jumps:
            self._inject()
        bottom = self._bottom_now()
        k = min(int(bottom / plan.dz_m + 1e-9), plan.n - 1)
        self._cmd = k
        commanded = (
            self._command_i < len(self._commands)
            and self._commands[self._command_i][0] <= self._i
            and self._apply_commands()
        )
        # A setting of the operator stands in for the planned command from then on.
        feed_ff = plan.p_feed_cmd_pa[k] if self._set_feed is None else self._set_feed
        omega_ff = plan.omega_cmd_rad_s[k] if self._set_omega is None else self._set_omega
        perc_ff = plan.p_perc_cmd_pa[k] if self._set_perc is None else self._set_perc
        measured = self.chain.out
        dp_rot = measured[2] - measured[3]
        omega = measured[4] / _RPM_PER_RAD_S
        rop = self._rop_meas
        if self._i >= self.max_steps:
            sm.finish("stopped")
        elif commanded:
            pass
        elif (
            self._action_i < len(self._actions)
            and bottom >= self._actions[self._action_i].at_md_m - sm.half_res_m
            and self._run_action()
        ):
            pass
        else:
            sm.update(
                bottom,
                measured[0],
                u[st.U_P_FEED],
                dp_rot,
                omega,
                omega_ff,
                rop,
                modes.saturated,
                self._md_read() - self.tracker.offset_m,
            )
        if sm.retracting and self.state != POSITION:
            self._hold_move = True  # the open sample ends at the depth that was reached
        self.state = sm.state
        reentering = sm.pass_id != self.pass_id
        if reentering:  # at the collar: the next pass runs in at the approach speed
            self.pass_id = sm.pass_id
            self._md_last = 0.0
            self._pass_bottom = self.tracker.bottom_m
            self._s[st.S_V] = self._v_approach
        if _NEW_DEPTH[self.state]:
            self._made_depth = True
        if sm.rod_count != self.rod_count:
            self.rod_count = sm.rod_count
            self._load_piece()
        # The loops close once the rate window holds samples of steady drilling only.
        if not sm.regulating:
            self._steady_samples = 0
        active = self._steady_samples >= len(self._ring)
        modes.update(feed_ff, omega_ff, perc_ff, rop, omega, dp_rot, active)
        if sm.driving:
            self.mode = MODE_DRIVE
            ramp = sm.ramp
            u[st.U_P_FEED] = modes.feed_pa * ramp * sm.feed_scale
            u[st.U_P_PERC] = modes.perc_pa * ramp
            u[st.U_OMEGA] = modes.omega_rad_s
            if self.state == REENTRY and self._top_hammer:
                u[st.U_P_PERC] = 0.0  # no percussion on the way back to the bottom
            if reentering:  # a prescribed move: the feed starts at its command
                self._s[st.S_P_FEED] = u[st.U_P_FEED]
        else:  # a pause or a retract: the bottom stays
            self.mode = MODE_HOLD
            u[st.U_P_FEED] = u[st.U_P_PERC] = 0.0
            u[st.U_OMEGA] = modes.omega_rad_s if sm.rotating and not sm.ended else 0.0
            u[st.U_V_MOVE] = -self._v_retract if sm.retracting and not self._hold_move else 0.0
            if (self.state == FLUSH_ONLY or sm.retracting) and self._flush_kind == FLUSH_HAMMER_AIR:
                u[st.U_P_PERC] = modes.perc_pa  # the air stays on; no blow reaches the bit
        piece = self._piece
        flushing = (sm.driving or sm.rotating) and not sm.ended
        u_return = self._u_return = self._flush(
            flushing, u[st.U_P_PERC], plan.supply_factor[piece], plan.water_head_m[piece]
        )
        u[st.U_CAPACITY] = cuttings.capacity_kg_s(
            self._capacity_ref, u_return, self._u_return_ref, plan.clearing_factor[piece]
        )
        # The return lines carry their set pressure while the drive is on.
        rig = self.rig
        self._p_feed_b = rig.actual.feed.return_pressure_pa if u[st.U_P_FEED] > 0.0 else 0.0
        self._p_rot_out = rig.actual.rotation.return_pressure_pa if u[st.U_OMEGA] > 0.0 else 0.0
        if self.state in (APPROACH, REENTRY):
            u[st.U_V_CAP] = u[st.U_V_FREE] = self._v_approach
        else:
            # A free advance runs at the speed limit of the feed even when the drive
            # limits are switched off: an unlimited feed would have no speed at all.
            u[st.U_V_FREE] = self._v_feed_max
            u[st.U_V_CAP] = self._v_feed_max if self._limits else float("inf")

    def _inject(self) -> None:
        """Start and end the injected faults of the measurement: a frozen channel and
        a jump of the depth sensor. A fault starts when the hole bottom reaches its
        depth and lasts its time; its truth event is written when it ends."""
        i, h = self._i, self._s[st.S_H]
        if self._freeze_end >= 0:
            if i >= self._freeze_end:
                self._end_freeze()
        elif self._freeze_i < len(self._freezes):
            fault = self._freezes[self._freeze_i]
            if h >= fault.at_md_m:
                k = self._ix[fault.channel]  # type: ignore[union-attr]
                self.chain.frozen, self.chain.frozen_value = k, self.chain.out[k]
                self.stage.hold = k
                self._freeze_end = i + max(1, round(fault.duration_s / self.dt))
                self._fault_md[0] = h
        if self._jump_end >= 0:
            if i >= self._jump_end:
                self._end_jump()
        elif self._jump_i < len(self._jumps):
            fault = self._jumps[self._jump_i]
            if h >= fault.at_md_m:
                self._md_jump = fault.size_m  # type: ignore[union-attr]
                self._jump_end = i + max(1, round(fault.duration_s / self.dt))
                self._fault_md[1] = h

    def _end_freeze(self) -> None:
        fault = self._freezes[self._freeze_i]
        self.chain.frozen = self.stage.hold = -1
        self._freeze_end = -1
        self._freeze_i += 1
        self._truth_events.append(
            {
                "md_start_m": self._fault_md[0],
                "md_end_m": self._s[st.S_H],
                "type": "sensor_fault",
                "cause": "frozen",
                "channel": fault.channel,  # type: ignore[union-attr]
            }
        )

    def _end_jump(self) -> None:
        fault = self._jumps[self._jump_i]
        self._md_jump = 0.0
        self._jump_end = -1
        self._jump_i += 1
        self._truth_events.append(
            {
                "md_start_m": self._fault_md[1],
                "md_end_m": self._s[st.S_H],
                "type": "sensor_fault",
                "cause": "depth_jump",
                "channel": "md_m",
                "magnitude": fault.size_m,  # type: ignore[union-attr]
            }
        )

    def _run_action(self) -> bool:
        """Hand the next step of the operating script to the state machine."""
        action = self._actions[self._action_i]
        taken = self.command(action.type, action.duration_s or 0.0, action.reason or "")
        if taken:
            self._action_i += 1
        return taken

    def _flush(
        self,
        flushing: bool,
        p_set_pa: float,
        supply_factor: float,
        water_head_m: float,
        dry_run: bool = False,
    ) -> float:
        """Flushing circuit for one controller period (docs/PHYSICS.md §5).

        Sets the hammer inlet and back pressure of a DTH hammer (eqs. D1 to D3 at the
        operating point), the true values of the flushing channels and returns the
        return velocity in the annulus (eqs. D6, D7). ``dry_run`` only returns the
        velocity: the reference of eq. C7.
        """
        kind = self._flush_kind
        back = pneumatics.back_pressure_pa(0.0, water_head_m)  # annulus loss: none (assumed)
        flow_p = flow_q = u_return = 0.0
        if kind == FLUSH_WATER:
            if flushing:
                flow_q, flow_p = self._water
                u_return = pneumatics.return_velocity_m_s(flow_q, self._annulus_m2)
        elif kind == FLUSH_AIR:
            if flushing:
                flow_q = max(0.0, self._air_supply * supply_factor - self._air_leak)
                flow_p = (
                    _ATM_PA
                    + self._air_line
                    + pneumatics.nozzle_loss_pa(self._k_nozzle, flow_q)
                    + back
                )
                u_return = pneumatics.return_velocity_m_s(
                    pneumatics.local_flow_m3_s(flow_q, _ATM_PA + back), self._annulus_m2
                )
            else:
                flow_p = _ATM_PA
        else:  # the hammer exhaust flushes the hole
            status = pneumatics.OK
            inlet = hammer_flow = 0.0
            if p_set_pa > 0.0:
                supply = self._air_supply * supply_factor
                key = (p_set_pa, supply)
                if key != self._air_key:
                    table_p, table_q = self._air_table
                    self._air_point = pneumatics.operating_point(
                        p_set_pa,
                        supply,
                        table_p,
                        table_q,
                        self._air_line,
                        self._air_leak,
                        self._air_bypass,
                    )
                    self._air_key = key
                inlet, hammer_flow, status = self._air_point
                # A stopped hammer takes nothing; leak and bypass still flow.
                flow_q = min(hammer_flow + self._air_other, supply)
                through = hammer_flow + self._air_bypass
                u_return = pneumatics.return_velocity_m_s(
                    pneumatics.local_flow_m3_s(through, _ATM_PA + back), self._annulus_m2
                )
            if dry_run:
                return u_return
            u = self._u
            u[st.U_P_PERC] = inlet if inlet > 0.0 else 0.0
            u[st.U_P_BACK] = back if hammer_flow > 0.0 or p_set_pa <= 0.0 else _NO_HAMMER_PA
            self._air_status = status
            self._track_supply(status == pneumatics.SUPPLY_SHORT and supply_factor >= 1.0)
        if dry_run:
            return u_return
        self._flow_p, self._flow_q = flow_p, flow_q
        return u_return

    def _track_supply(self, short: bool) -> None:
        """A compressor that cannot hold the set pressure, as a truth event. An injected
        supply drop is in the plan already."""
        h = self._s[st.S_H]
        if short and self._short_from is None:
            self._short_from = h
        elif not short and self._short_from is not None:
            self._truth_events.append(
                {
                    "md_start_m": self._short_from,
                    "md_end_m": h,
                    "type": "supply_drop",
                    "cause": "demand",
                }
            )
            self._short_from = None

    def _end(self, reason: str) -> None:
        """The state machine ended the hole."""
        bottom = min(self._bottom_now(), self.plan.length_m)
        self.end_reason = reason
        if END_STATE[reason] == FAULT:
            self._add_event("fault", self.t_s, self.t_s, bottom, bottom, self.sm.fault_cause)
        self._add_event("end", self.t_s, self.t_s, bottom, bottom, reason)
        self._ending = True
        # The sample in which the hole ends holds the means up to the end, not a blend
        # with the drives running down.
        n_partial = self._i % self.n_sample
        if n_partial:
            self._end_steps = n_partial
            self.chain.close(n_partial, self._means)
            self._acc_end = list(self._acc)

    # ------------------------------------------------------------------- logger

    def _true_values(self) -> None:
        """True values of the channels for the state as it is (start of a hole)."""
        tv, s, o = self._tv, self._s, self._o
        tv[0] = o[st.O_P_FEED]  # what the cylinder holds: nothing before the first step
        tv[1] = self._p_feed_b
        tv[2] = self._p_rot_out + o[st.O_T_HEAD] * self._per_torque_pa
        tv[3] = self._p_rot_out
        tv[4] = s[st.S_OMEGA] * _RPM_PER_RAD_S
        if self._extra == 1:
            tv[5] = s[st.S_P_PERC]
            tv[6] = st.f_blow(s[st.S_P_PERC], self._c[st.C_F_RATED], self._c[st.C_P_RATED])
            tv[7] = self._flow_p
            tv[8] = self._flow_q
        elif self._extra == 2:
            tv[5] = s[st.S_P_PERC] + self._air_line + _ATM_PA
            tv[6] = self._flow_q
        else:
            tv[5] = self._flow_p
            tv[6] = self._flow_q

    def _track_faults(self, bottom_m: float) -> None:
        """Random faults of the sensors as truth events; samples in a row are one event."""
        fault, factor = self.stage.fault, self.stage.factor
        open_faults = self._faults
        for i in range(len(fault)):
            kind = fault[i]
            entry = open_faults.get(i)
            if entry is not None and entry[0] != kind:
                self._truth_events.append(
                    {
                        "md_start_m": entry[1],
                        "md_end_m": entry[2],
                        "type": "sensor_fault",
                        "cause": FAULT_NAMES[entry[0]],
                        "channel": self.chain_names[i],
                        "magnitude": entry[3],
                    }
                )
                del open_faults[i]
                entry = None
            if kind != FAULT_NONE:
                if entry is None:
                    open_faults[i] = [kind, bottom_m, bottom_m, factor[i]]
                else:
                    entry[2] = bottom_m
                    if factor[i] > entry[3]:
                        entry[3] = factor[i]

    def _close_sample(self) -> None:
        """Write one sample of the time log and pass it on to the depth log."""
        n, acc, s, o = self.n_sample, self._acc, self._s, self._o
        period_s = self.period_s
        ended = self._end_steps
        if ended:
            n, acc, period_s = ended, self._acc_end, ended * self.dt
        state = self.state
        t = self.t_s
        md = self._md_read()  # depth sensor: quantization only
        tracker = self.tracker
        length = self.plan.length_m
        before = min(tracker.bottom_m, length)
        made_depth = self._made_depth or _NEW_DEPTH[state]
        self._made_depth = False
        depth_error = tracker.update(md, made_depth)
        bottom = min(tracker.bottom_m, length)  # the depth log ends with the plan
        if depth_error != self._depth_error:  # the logger's own finding
            self._depth_error = depth_error
            if depth_error:
                self._open_event("depth_jump")
            else:
                self._close_event("depth_jump")
        new_m = bottom - before
        if new_m > 0.0:
            self._last_advance_i = self._i
        drilling = made_depth and self._i - self._last_advance_i <= self._hold_steps

        # Sensors: sample means, then noise, saturation and quantization (eq. L2).
        k = self._piece
        stage, means = self.stage, self._means
        if not ended:
            self.chain.close(n, means)
        scale = None
        if stage.noise is not None:
            scale = self._scale
            scale[2] = 1.0 + self._rot_noise_gain * self._fracture_index[k]
        saturated = stage.apply(means, scale)
        if stage.noise is not None:
            self._track_faults(bottom)
        chain_values = stage.values
        values = [chain_values[i] for i in self._logged]
        cut = stage.saturated
        # A value cut at an end of its range repeats without being frozen.
        repeat = self._repeat
        repeat.update(
            [float("nan") if cut[i] else chain_values[i] for i in self._logged], t, bottom
        )
        for j, name in enumerate(self.channels):
            key = "value_frozen:" + name
            if repeat.frozen(j):
                if key not in self._open:
                    self._open_event("value_frozen", key, repeat.t_start_s[j], repeat.md_start_m[j])
            elif key in self._open:
                self._close_event(key, name)
        nan = float("nan")
        usable = {
            name: nan if cut[self._ix[name]] else chain_values[self._ix[name]]
            for name in self.channels
        }
        wob, torque, works = self._derive.sample(usable, new_m, bottom, self.rod_count, period_s)
        bits = 0 if drilling else int(q.QualityBit.NON_DRILLING)
        if depth_error:
            bits |= int(q.QualityBit.DEPTH_ERROR)
        if saturated and any(cut[i] for i in self._logged):
            bits |= int(q.QualityBit.SATURATED)
        if state in (LIMIT, ANTI_JAM):
            bits |= int(q.QualityBit.CONTROL_INTERVENTION)
        if state == REENTRY or (self.pass_id > PASS_ID and tracker.bottom_m <= self._pass_bottom):
            # Inside the depth of the last pass: until this pass makes new depth.
            bits |= int(q.QualityBit.REENTRY)

        # Truth means over the steps in which the feed drove: a pause that starts or
        # ends inside the sample is not blended in.
        n_drive = acc[A_STEPS] or 1.0
        truth_means = (
            acc[A_FORCE] / n_drive,
            acc[A_TORQUE] / n_drive,
            acc[A_E_ABS] / n_drive,
            acc[A_ETA_CONTACT] / n_drive,
            self._u[st.U_ETA_TRANSFER],
            o[st.O_ETA_WEAR],
            s[st.S_WEAR],
            acc[A_DP_PERC] / n_drive,
            acc[A_U_RETURN] / n_drive,
            o[st.O_ETA_CLEAR],
            s[st.S_M_CUT],
        )
        truth_sums = (acc[A_TIME], acc[A_ROCK], acc[A_ENERGY])
        totals = self.totals
        totals.energy_j += acc[A_ENERGY]
        totals.rock_length_m += acc[A_ROCK]
        totals.cuttings_in_kg += acc[A_M_IN]
        totals.cuttings_out_kg += acc[A_M_OUT]
        if o[st.O_FORCE] > totals.force_max_n:
            totals.force_max_n = o[st.O_FORCE]
        if state == REENTRY:
            # Through the depth that the last pass drilled: the sample lies where the
            # bit is, and none of it is new depth.
            end = min(max(tracker.corrected_md_m, 0.0), max(bottom - _REENTRY_TOL_M, 0.0))
            start = min(self._md_last, end)
            self._md_last = end
            self.aggregator.add(
                self.pass_id,
                period_s,
                start,
                end,
                False,
                (*values, wob, torque, *truth_means),
                works,
                bits & ~int(q.QualityBit.NON_DRILLING),
                state,
                self.rod_count,
                truth_sums,
            )
        elif state not in _OUT_OF_HOLE or new_m > 0.0:
            self.aggregator.add(
                self.pass_id,
                period_s,
                before,
                bottom,
                drilling,
                (*values, wob, torque, *truth_means),
                works,
                bits & ~int(q.QualityBit.NON_DRILLING),
                state,
                self.rod_count,
                truth_sums,
            )
        ring, j = self._ring, self._ring_i
        self._rop_meas = (tracker.bottom_m - ring[j]) / self._window_s
        ring[j] = tracker.bottom_m
        self._ring_i = (j + 1) % len(ring)
        self._steady_samples += 1

        seq = self.config_state.seq = self.config_state.seq + 1
        u = self._u
        rop = new_m / period_s
        self._samples.append(
            (
                self.pass_id,
                t,
                seq,
                md,
                tracker.bottom_m,
                self.rod_count,
                state,
                u[st.U_P_FEED],
                u[st.U_OMEGA] * _RPM_PER_RAD_S,
                *values,
                rop,
                bits,
            )
        )
        self._sample_truth.append(
            (
                s[st.S_X],
                s[st.S_H],
                o[st.O_FORCE],
                o[st.O_TORQUE],
                o[st.O_T_HEAD],
                s[st.S_OMEGA],
                o[st.O_RATE],
                o[st.O_E_ABS],
                o[st.O_ETA_CONTACT],
                o[st.O_ETA_CLEAR],
                s[st.S_M_CUT] if self._cuttings else float("nan"),
                s[st.S_WEAR],
                o[st.O_DP_PERC],
            )
        )
        if self.on_sample is not None:
            self.on_sample(
                {
                    "hole_id": self.hole.hole_id,
                    "pass_id": self.pass_id,
                    "t_s": t,
                    "seq": seq,
                    "md_m": md,
                    "bottom_m": tracker.bottom_m,
                    "state": STATES[state],
                    **dict(zip(self.channels, values, strict=True)),
                    "rop_m_s": rop,
                    "quality": bits,
                }
            )
        acc = self._acc
        for j in range(N_ACC):
            acc[j] = 0.0
        self._hold_move = False

    def _finish(self, i: int) -> None:
        if not self._ending:  # out of time between two controller periods
            self._i = i
            self.sm.finish("stopped")
            self.state = self.sm.state
        self._track_supply(False)
        # Faults and logger events that are still open end with the hole.
        if self._freeze_end >= 0:
            self._end_freeze()
        if self._jump_end >= 0:
            self._end_jump()
        for key in list(self._open):
            self._close_event(key, key.partition(":")[2])
        self.stage.fault[:] = [FAULT_NONE] * len(self.stage.fault)
        self._track_faults(self.tracker.bottom_m)
        self.aggregator.close()
        self.done = True
        for _, command in self._commands[self._command_i :]:
            self._log_command(command, False, "the hole ended before its time")
        self._command_i = len(self._commands)
        totals = self.totals
        totals.steps = i
        totals.time_s = i * self.dt
        totals.bottom_true_m = self._s[st.S_H]
        totals.cuttings_left_kg = self._s[st.S_M_CUT]

    # ------------------------------------------------------------------- tables

    def output(self) -> HoleOutput:
        """Tables of the finished hole. Updates the state of the configuration."""
        if not self.done:
            raise RuntimeError("the hole is not finished")
        rig, plan, hole, cfg = self.rig, self.plan, self.hole, self.cfg
        state = self.config_state
        rows = self.aggregator.rows
        agg = self.aggregator
        index = np.array([row.index for row in rows], dtype=int)
        # The same depth keys as the quasi-static engine: whole pieces times their length.
        per = round(agg.interval_m / plan.dz_m)
        from_md = index * per * plan.dz_m
        to_md = np.minimum((index + 1) * per, plan.n) * plan.dz_m
        mid_md = 0.5 * (from_md + to_md)
        xyz = hole.log_points(mid_md)
        new_length = np.array([row.new_length_m for row in rows])
        t_valid = np.array([row.t_valid_s for row in rows])
        t_total = np.array([row.t_total_s for row in rows])
        rod_count = np.array([row.rod_count for row in rows], dtype=int)
        n_ch = len(self.channels)
        n_mean = n_ch + len(DERIVED_MEANS) + len(TRUTH_MEANS)
        means = np.array([[row.channel_mean(i) for i in range(n_mean)] for row in rows]).reshape(
            len(rows), n_mean
        )
        measured = {name: means[:, i] for i, name in enumerate(self.channels)}
        for name, values in measured.items():
            # The mean of values cut at the top of the range is the top of the range,
            # whatever the rounding of the weighted sum.
            high = rig.sensors[name].range[1]
            measured[name] = np.where(np.isclose(values, high, rtol=1e-12, atol=0.0), high, values)
        derived = {name: means[:, n_ch + i] for i, name in enumerate(DERIVED_MEANS)}
        n_ch2 = n_ch + len(DERIVED_MEANS)
        truth_mean = {name: means[:, n_ch2 + i] for i, name in enumerate(TRUTH_MEANS)}
        sums = np.array([row.truth for row in rows]).reshape(len(rows), len(TRUTH_SUMS))
        with np.errstate(divide="ignore", invalid="ignore"):
            rop = np.where(t_valid > 0, new_length / t_valid, 0.0)
        works = {
            name: np.array([row.work(j) for row in rows]) for j, name in enumerate(ch.WORK_COLUMNS)
        }
        volume = rig.bit_area_m2 * new_length
        timed = rig.logger.log_mode != "depth"
        blank = np.full(len(rows), np.nan)
        n_samples = np.array([row.n_samples for row in rows], dtype=int)
        n_missing = np.array([row.n_missing for row in rows], dtype=float)
        n_values = np.array([row.n_values for row in rows], dtype=float) + n_samples
        state_main = np.asarray(STATES, dtype=object)[[row.state_main() for row in rows]]
        bit = q.QualityBit
        calibration_missing = not (rig.logger.calib_wob and rig.logger.calib_torque)
        interval = pd.DataFrame(
            {
                "hole_id": hole.hole_id,
                "pass_id": [row.pass_id for row in rows],
                "from_md_m": from_md,
                "to_md_m": to_md,
                "config_id": rig.config_id,
                "run_id": state.run_id,
                "rod_count": rod_count,
                "e_m": xyz[:, 0],
                "n_m": xyz[:, 1],
                "u_m": xyz[:, 2],
                "t_valid_s": t_valid if timed else blank,
                "t_total_s": t_total if timed else blank,
                "new_length_m": new_length,
                **measured,
                "rop_m_s": rop,
                **derived,
                **works,
                "work_lost_J": [row.work_lost_j for row in rows],
                "volume_new_m3": volume,
                "se_MPa": units.pa_to_mpa(specific_energy_pa(rig, works, volume)),
                "n_samples": n_samples,
                "missing_frac": np.divide(
                    n_missing, n_values, out=np.zeros(len(rows)), where=n_values > 0
                ),
                **({"state_main": state_main} if rig.logger.exports_state else {}),
                **{
                    q.qfrac_column(value): [row.bit_fraction(int(value)) for row in rows]
                    for value in (
                        bit.DEPTH_ERROR,
                        bit.REENTRY,
                        bit.SATURATED,
                        bit.CONTROL_INTERVENTION,
                    )
                },
                q.qfrac_column(bit.CALIBRATION_MISSING): float(calibration_missing),
            }
        )

        # Truth: rock of each interval from the plan, the rest from the run.
        rock = plan.rock
        groups = RecordGroups.build(plan.n, round(rig.logger.depth_interval_m / plan.dz_m))
        unit_id = groups.mode(rock.unit_id, len(plan_unit_names(cfg)))[index]
        coef = plan.coefficients
        params = (
            {"f0_N": coef.f0_n, "k_cut_MPa": units.pa_to_mpa(coef.k_cut_pa)}
            if not self.percussive
            else {
                "s_break_MPa": units.pa_to_mpa(coef.s_break_pa),
                "e_threshold_J": coef.e_threshold_j,
            }
        )
        t_true, rock_length, energy = sums[:, 0], sums[:, 1], sums[:, 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            rop_true = np.where(t_true > 0, rock_length / t_true, 0.0)
        rock_truth = {
            "unit_id": unit_id,
            "ucs_MPa": units.pa_to_mpa(groups.mean(rock.ucs_pa))[index],
            "abrasivity": groups.mean(rock.abrasivity)[index],
            "fracture_index": groups.mean(rock.fracture_index)[index],
            "void_frac": groups.mean(rock.is_void)[index],
            **{name: groups.mean(values)[index] for name, values in params.items()},
        }
        if plan.crossings:
            # Only the intervals that a joint or a thin layer touches change.
            touched = np.zeros(len(rows), dtype=bool)
            for crossing in plan.crossings:
                touched |= (to_md > crossing.md_start_m) & (from_md < crossing.md_end_m)
            # A later pass repeats intervals: the rock is found once per interval.
            first, inverse = np.unique(index, return_index=True, return_inverse=True)[1:]
            with_planes = _rock_truth_with_planes(
                plan, self.percussive, len(plan_unit_names(cfg)), from_md[first], to_md[first]
            )
            rock_truth = {
                name: np.where(touched, with_planes[name][inverse], values)
                for name, values in rock_truth.items()
            }
        unit_id = rock_truth.pop("unit_id")
        truth: dict[str, Any] = {
            "hole_id": hole.hole_id,
            "pass_id": [row.pass_id for row in rows],
            "from_md_m": from_md,
            "to_md_m": to_md,
            "unit_id": unit_id,
            "unit_name": np.asarray(plan_unit_names(cfg), dtype=object)[unit_id],
            **rock_truth,
            "wob_true_N": truth_mean["wob_true_N"],
            "torque_bit_true_Nm": truth_mean["torque_bit_true_Nm"],
        }
        if self.percussive:
            truth |= {name: truth_mean[name] for name in ("e_abs_J", "eta_transfer", "eta_contact")}
        truth |= {
            "eta_clear": truth_mean["eta_clear"],
            "m_cut_kg": truth_mean["m_cut_kg"] if self._cuttings else np.nan,
            "eta_wear": truth_mean["eta_wear"],
            "wear_w": truth_mean["wear_w"],
            "rock_length_m": rock_length,
            "rop_true_m_s": rop_true,
            "se_true_MPa": units.pa_to_mpa(se_bin_pa(energy, rig.bit_area_m2 * rock_length)),
        }
        if rig.method == "DTH":
            truth["dp_hammer_Pa"] = truth_mean["dp_hammer_Pa"]
        truth["u_return_m_s"] = truth_mean["u_return_m_s"]
        truth["state_true"] = state_main

        geology = SimpleNamespace(
            rock=rock,
            eta_transfer=np.asarray(plan.eta_transfer) if self.percussive else None,
            joints=plan.joints,
        )
        model = SimpleNamespace(method="top_hammer" if rig.method == "TH" else "other")
        truth_events = _geology_events(geology, plan_grid_names(cfg), plan.dz_m, model)  # type: ignore[arg-type]
        truth_events = sorted(
            truth_events + self._truth_events + _flush_events(plan) + _joint_events(plan),
            key=lambda event: event["md_start_m"],
        )
        for event in truth_events:
            event |= {"hole_id": hole.hole_id, "pass_id": PASS_ID}

        sample = sample_truth = None
        if timed:
            sample, sample_truth = self._sample_tables()

        # Carry the state to the next hole.
        s = self._s
        t_end = self.t0 + self.totals.time_s
        state.bit_drilled_m += s[st.S_H]
        state.wear_w = s[st.S_WEAR]
        state.eta_wear = float(np.exp(-rig.actual.wear.k_eta * s[st.S_WEAR]))
        state.clock_s = t_end + cfg.engine.move_time_s
        state.holes_drilled += 1
        state.run_hole_first = state.run_hole_first or hole.hole_id
        state.run_hole_last = hole.hole_id
        return HoleOutput(
            interval=interval,
            interval_truth=pd.DataFrame(truth),
            # In the order in which they started (an event is written when it ends).
            events=sorted(self._events, key=lambda event: event["t_start_s"]),
            truth_events=truth_events,
            t_start_s=self.t0,
            t_end_s=t_end,
            steps=self.totals,
            end_reason=self.end_reason,
            sample=sample,
            sample_truth=sample_truth,
            commands=list(self.command_log),
        )

    def _sample_tables(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        rig = self.rig
        columns = [
            "pass_id",
            "t_s",
            "seq",
            "md_m",
            "bottom_m",
            "rod_count",
            "state",
            "feed_cmd",
            "rpm_cmd",
            *self.channels,
            "rop_m_s",
            "quality",
        ]
        sample = pd.DataFrame(self._samples, columns=columns)
        state_name = np.asarray(STATES, dtype=object)[sample["state"].to_numpy(dtype=int)]
        key = sample[["pass_id", "t_s", "seq"]].copy()
        key.insert(0, "hole_id", self.hole.hole_id)
        sample.insert(0, "hole_id", self.hole.hole_id)
        mode: Any = rig.entry.control.mode  # type: ignore[union-attr]
        if self._mode_changes:  # the mode of each sample: the last change before it
            starts = [start for start, _ in self._mode_changes]
            names = np.asarray([mode] + [name for _, name in self._mode_changes], dtype=object)
            mode = names[np.searchsorted(starts, np.arange(len(sample)), side="right")]
        sample.insert(sample.columns.get_loc("state"), "mode", mode)
        sample["state"] = state_name
        if not rig.logger.exports_state:
            sample = sample.drop(columns="state")
        truth_columns = [
            "x_bit_m",
            "h_bottom_m",
            "wob_true_N",
            "torque_bit_true_Nm",
            "torque_head_true_Nm",
            "rot_speed_true_rad_s",
            "rop_true_m_s",
            "e_abs_J",
            "eta_contact",
            "eta_clear",
            "m_cut_kg",
            "wear_w",
            "dp_hammer_Pa",
        ]
        truth = pd.DataFrame(self._sample_truth, columns=truth_columns)
        if not self.percussive:
            truth = truth.drop(columns=["e_abs_J", "eta_contact"])
        if rig.method != "DTH":
            truth = truth.drop(columns="dp_hammer_Pa")
        truth["state_true"] = state_name
        return sample, pd.concat([key, truth], axis=1)


def hammer_table(rig: RigConfig) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Consumption table of the DTH hammer of a configuration. A hammer without a
    published table gets a straight line through the assumed flow at its rated
    pressure, from zero up to twice that pressure."""
    if rig.air_table is not None:
        return rig.air_table
    dyn, spec = rig.actual_dyn, rig.actual.impact
    if dyn is None or spec is None:
        return (0.0, 1.0), (0.0, 0.0)
    p, flow = spec.pressure_rated_pa, dyn.air_hammer_flow_m3_s
    return (0.0, p, 2.0 * p), (0.0, flow, 2.0 * flow)


def _joint_events(plan: HolePlan) -> list[dict[str, Any]]:
    """Crossings of the hole with joints and thin layers as truth events. The depths
    bound the apparent length (eq. G4); ``magnitude`` is the thickness along the normal."""
    return [
        {
            "md_start_m": crossing.md_start_m,
            "md_end_m": crossing.md_end_m,
            "type": "joint_cross",
            "cause": crossing.plane.joint_id,
            "magnitude": crossing.plane.thickness_m,
        }
        for crossing in plan.crossings
    ]


def _rock_truth_with_planes(
    plan: HolePlan, percussive: bool, n_units: int, from_md: np.ndarray, to_md: np.ndarray
) -> dict[str, np.ndarray]:
    """Rock columns of the truth intervals of a hole that crosses joints or thin
    layers: means weighted by length over the pieces of the grid cut at the edges of
    the crossings. A thin layer brings the rock of its unit, a filled joint weakens the
    rock, an open joint counts as void."""
    dz, n, rock, coef = plan.dz_m, plan.n, plan.rock, plan.coefficients
    cuts = {k * dz for k in range(n + 1)}
    for crossing in plan.crossings:
        cuts |= {crossing.md_start_m, crossing.md_end_m}
    edges = np.array(sorted(cuts))
    start, end = edges[:-1], edges[1:]
    keep = end > start
    start, end = start[keep], end[keep]
    mid = 0.5 * (start + end)
    piece = np.minimum((mid / dz).astype(int), n - 1)
    names = ("s_break_pa", "e_threshold_j") if percussive else ("f0_n", "k_cut_pa")
    values = {
        "ucs_pa": rock.ucs_pa[piece].astype(float),
        "abrasivity": rock.abrasivity[piece].astype(float),
        "fracture_index": rock.fracture_index[piece].astype(float),
        "void": rock.is_void[piece].astype(float),
        **{name: getattr(coef, name)[piece].astype(float) for name in names},
    }
    unit = rock.unit_id[piece].astype(int)
    for overlay in plan.overlays:
        inside = (mid >= overlay.start_m) & (mid < overlay.end_m)
        if overlay.truth is not None:
            unit[inside] = int(overlay.truth["unit_id"])
            for name in ("ucs_pa", "abrasivity", "fracture_index", *names):
                values[name][inside] = overlay.truth[name]
        else:
            for name in ("ucs_pa", *names):
                values[name][inside] *= overlay.factor
    for a, b, cause in plan.gaps:
        if cause == "joint":
            values["void"][(mid >= a) & (mid < b)] = 1.0
    # Length-weighted means by interval.
    weight = end - start
    rows = np.searchsorted(from_md, mid, side="right") - 1
    inside = (rows >= 0) & (mid < to_md[np.clip(rows, 0, len(to_md) - 1)])
    rows, weight = rows[inside], weight[inside]
    total = np.bincount(rows, weight, minlength=len(from_md))
    with np.errstate(divide="ignore", invalid="ignore"):
        mean = {
            name: np.bincount(rows, weight * column[inside], minlength=len(from_md)) / total
            for name, column in values.items()
        }
    share = np.stack(
        [
            np.bincount(rows, weight * (unit[inside] == u), minlength=len(from_md))
            for u in range(n_units)
        ]
    )
    out = {
        "unit_id": share.argmax(axis=0),
        "ucs_MPa": units.pa_to_mpa(mean["ucs_pa"]),
        "abrasivity": mean["abrasivity"],
        "fracture_index": mean["fracture_index"],
        "void_frac": mean["void"],
    }
    if percussive:
        out |= {
            "s_break_MPa": units.pa_to_mpa(mean["s_break_pa"]),
            "e_threshold_J": mean["e_threshold_j"],
        }
    else:
        out |= {"f0_N": mean["f0_n"], "k_cut_MPa": units.pa_to_mpa(mean["k_cut_pa"])}
    return out


def _flush_events(plan: HolePlan) -> list[dict[str, Any]]:
    """Injected causes of the flushing circuit as truth events: runs of pieces."""
    dz = plan.dz_m
    events: list[dict[str, Any]] = []
    factor = np.asarray(plan.supply_factor)
    for a, b in _runs(factor < 1.0):
        events.append(
            {
                "md_start_m": a * dz,
                "md_end_m": b * dz,
                "type": "supply_drop",
                "cause": "injected",
                "magnitude": float(factor[a:b].min()),
            }
        )
    head = np.asarray(plan.water_head_m)
    clearing = np.asarray(plan.clearing_factor)
    for a, b in _runs(clearing < 1.0):
        events.append(
            {
                "md_start_m": a * dz,
                "md_end_m": b * dz,
                "type": "clearing_loss",
                "cause": "injected",
                "magnitude": float(clearing[a:b].min()),
            }
        )
    for a, b in _runs(head > 0.0):
        events.append(
            {
                "md_start_m": a * dz,
                "md_end_m": b * dz,
                "type": "backpressure_rise",
                "cause": "water_head",
                "magnitude": float(pneumatics.back_pressure_pa(0.0, float(head[a:b].max()))),
            }
        )
    return events


def plan_unit_names(cfg: Scenario) -> tuple[str, ...]:
    return tuple(cfg.geology.unit_names)


def plan_grid_names(cfg: Scenario) -> Any:
    """What ``_geology_events`` reads of the rock grid: the unit names."""
    return SimpleNamespace(unit_names=plan_unit_names(cfg))


class _Deriver:
    """Derived channels and works of one sample from its measured values with the
    nominal mechanism (eqs. A1 to A4, H1, W5; docs/DATA_CONTRACT.md §3.7).

    A value is NaN if a channel it needs is not recorded, blank or saturated, or if
    the configuration has no calibration for it. Float arithmetic of
    ``measurement.channels.derive_wob_n`` and ``derive_torque_nm``.
    """

    def __init__(self, rig: RigConfig, theta_deg: float) -> None:
        nominal, dyn = rig.nominal, rig.nominal_dyn
        assert dyn is not None
        feed, string = nominal.feed, nominal.string
        self.calib_wob, self.calib_torque = rig.logger.calib_wob, rig.logger.calib_torque
        self.area_a, self.area_b = feed.area_a_m2, feed.area_b_m2
        self.ratio_eff, self.loss = feed.ratio * feed.efficiency, feed.loss_n
        self.gravity = 0.0 if feed.includes_weight else units.G_M_S2 * cos(radians(theta_deg))
        self.drag = string.drag_n
        self.first, self.rod = string.first_rod_length_m, string.rod_length_m
        self.rod_mass = string.rod_mass_kg_per_m
        self.tool_mass = string.bit_mass_kg + string.hammer_mass_kg
        self.torque_per_pa = nominal.rotation.torque_per_pa
        self.idle = dyn.idle_torque_nm
        self.impact = nominal.impact if rig.method == "TH" else None

    def mass_kg(self, rod_count: int, md_m: float) -> float:
        """Nominal mass below the force boundary (``m_eff`` of eq. A3)."""
        if self.rod is None or self.first is None:
            length = md_m
        else:
            length = self.first + (rod_count - 1) * self.rod
        return length * self.rod_mass + self.tool_mass

    def sample(
        self,
        values: dict[str, float],
        new_m: float,
        md_m: float,
        rod_count: int,
        period_s: float,
    ) -> tuple[float, float, list[float]]:
        """``wob_N``, ``torque_bit_Nm`` and the axial, rotary and impact work."""
        nan = float("nan")
        wob = torque = work_rot = work_impact = nan
        if self.calib_wob and "p_feed_A" in values and "p_feed_B" in values:
            f_cyl = values["p_feed_A"] * self.area_a - values["p_feed_B"] * self.area_b
            wob = (
                self.ratio_eff * f_cyl
                - self.loss
                + self.mass_kg(rod_count, md_m) * self.gravity
                - self.drag
            )
            if wob < 0.0:  # eq. A4 (a NaN stays a NaN)
                wob = 0.0
        if self.calib_torque and "p_rot_in" in values and "p_rot_out" in values:
            # Head torque with the nominal drive less the nominal idle torque (eq. H7):
            # the wall torque and the acceleration stay in it.
            torque = (values["p_rot_in"] - values["p_rot_out"]) * self.torque_per_pa - self.idle
            if "rpm" in values:
                work_rot = torque * values["rpm"] / _RPM_PER_RAD_S * period_s
        spec = self.impact
        if spec is not None and "p_perc" in values:
            p = values["p_perc"]
            if p == p:
                energy = impact.blow_energy_float_j(p, spec.energy_rated_j, spec.pressure_rated_pa)
                freq = (
                    values["freq_hz"]
                    if "freq_hz" in values
                    else impact.blow_freq_float_hz(p, spec.freq_rated_hz, spec.pressure_rated_pa)
                )
                work_impact = energy * freq * period_s
        return wob, torque, [wob * new_m, work_rot, work_impact]


def specific_energy_pa(
    rig: RigConfig, works: dict[str, np.ndarray], volume_m3: np.ndarray
) -> np.ndarray:
    """Specific energy of each interval from its works (eq. S4): axial and rotary
    work, and the impact work for a top hammer. Blank if a part is blank or negative."""
    parts = [works["work_axial_J"], works["work_rot_J"]]
    if rig.method == "TH":
        parts.append(works["work_impact_J"])
    valid = np.all([part >= 0 for part in parts], axis=0)
    return np.where(valid, se_bin_pa(sum(parts), volume_m3), np.nan)


def simulate_hole(
    hole: Hole,
    grid: RockGrid,
    rig: RigConfig,
    model: InteractionModel,
    state: ConfigState,
    cfg: Scenario,
    rngs: HoleRngs,
    operator_factors: dict[str, float] | None = None,
) -> HoleOutput:
    """Drill one hole in the time domain: log rows, truth rows and events. Updates
    ``state``."""
    plan = build_plan(hole, grid, rig, model, cfg, rngs, operator_factors)
    run = HoleRun(plan, rig, model, state, cfg, rngs)
    run.run()
    return run.output()
