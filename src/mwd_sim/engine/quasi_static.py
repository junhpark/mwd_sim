"""Quasi-static engine (L0): one hole as arrays along depth (docs/ARCHITECTURE.md §4).

The engine turns the commands of a configuration into the load at the bit, calls the
interaction model and writes what a logger would record (``log`` tables) apart from
what only the simulator knows (``truth`` tables), in the form of the data contract.

Order of the calculation along one hole (docs/v0/PHYSICS.md §5, docs/PHYSICS.md):
rock samples -> commands -> axial force (eqs. A1 to A4) -> impact transfer -> torque
limit (eq. H5) -> interaction model -> fracture and void -> speed limit -> rod change
-> channels -> depth intervals (eq. L1) -> sensor model -> derived channels.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from mwd_sim import units
from mwd_sim.config import Scenario, Seeds
from mwd_sim.contract import tables
from mwd_sim.drilling.pattern import Hole, check_holes_in_grid, generate_holes
from mwd_sim.engine import effects as fx
from mwd_sim.engine.controls import control_names, draw_operator_factors, generate_controls
from mwd_sim.equipment.rig_config import RigConfig, WearSpec
from mwd_sim.geology.build import build_grid
from mwd_sim.geology.grid import RockGrid, RockSamples
from mwd_sim.geology.labels import make_labels
from mwd_sim.interaction import BitLoad, BitResponse, InteractionModel, ToolState, make_model
from mwd_sim.interaction import simple_v0 as v0
from mwd_sim.interaction.energy import se_bin_pa
from mwd_sim.measurement import channels as ch
from mwd_sim.measurement import quality as q
from mwd_sim.measurement.logger import RecordGroups, interval_rate_m_s, step_time_s
from mwd_sim.measurement.sensors import apply_sensor
from mwd_sim.mechanics import axial, impact
from mwd_sim.trajectory.plan import plan_survey

# Independent random streams, keyed so that changing the number or order of holes
# does not change the geology (docs/ARCHITECTURE.md §8).
_STREAM_GEOLOGY, _STREAM_RIG, _STREAM_HOLE, _STREAM_OPERATOR, _STREAM_LABEL = range(5)
_BISECTION_STEPS = 60
_WEAR_PASSES = 4  # fixed-point passes for the wear along one hole (eqs. C4 to C6)
PASS_ID = 1  # the quasi-static engine drills every hole in one pass

STATE_COLLAR, STATE_DRILL, STATE_LIMIT, STATE_ROD_CHANGE = "COLLAR", "DRILL", "LIMIT", "ROD_CHANGE"
_STATES = (STATE_DRILL, STATE_COLLAR, STATE_LIMIT, STATE_ROD_CHANGE)  # ties go to the first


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

    @property
    def run_id(self) -> str:
        return f"{self.config_id}-B{self.run_index:02d}"


@dataclass(frozen=True)
class HoleSteps:
    """True quantities at every simulation step of one hole (arrays of length n)."""

    md_m: np.ndarray
    rock: RockSamples
    rop_m_s: np.ndarray  # new penetration; zero where the bit does not advance
    wob_n: np.ndarray  # NaN for a model without a bit force
    torque_nm: np.ndarray  # NaN for a model without a bit torque
    rot_speed_rad_s: np.ndarray | None
    e_abs_j: np.ndarray | None  # absorbed energy per blow
    freq_hz: np.ndarray | None
    eta_transfer: np.ndarray | None
    eta_contact: np.ndarray | None
    eta_wear: np.ndarray
    wear_w: np.ndarray  # at the start of each step
    wear_w_end: float  # after the last step
    params: dict[str, np.ndarray]
    channels: dict[str, np.ndarray]  # true value of each measured channel except the rate
    limit_active: np.ndarray
    in_void: np.ndarray
    rod_mask: np.ndarray
    rod_starts: np.ndarray
    pause_s: np.ndarray
    joints: np.ndarray
    state: np.ndarray  # index into _STATES


@dataclass(frozen=True)
class HoleOutput:
    interval: pd.DataFrame
    interval_truth: pd.DataFrame
    events: list[dict[str, Any]]
    truth_events: list[dict[str, Any]]
    t_start_s: float
    t_end_s: float
    steps: HoleSteps


@dataclass(frozen=True)
class RunResult:
    """Result of one run: the tables of the data contract plus the rock grid."""

    scenario: Scenario
    grid: RockGrid
    holes: list[Hole]
    rig_configs: list[RigConfig]
    log: dict[str, pd.DataFrame]
    truth: dict[str, pd.DataFrame]
    steps: dict[str, HoleSteps] = field(default_factory=dict, repr=False)

    @property
    def name(self) -> str:
        return self.scenario.name

    @property
    def interval(self) -> pd.DataFrame:
        return self.log["interval"]

    @property
    def interval_truth(self) -> pd.DataFrame:
        return self.truth["interval_truth"]


# ----------------------------------------------------------------- one hole: physics


def _legacy_percussive(model: InteractionModel) -> bool:
    return model.name == "simple_v0" and model.method != "rotary"


def _injected_efficiency(cfg: Scenario, config_id: str, md: np.ndarray) -> np.ndarray:
    """Product of the tool efficiency factors injected over depth ranges of this
    configuration (``effects.injections``, type ``tool_efficiency``)."""
    factor = np.ones(len(md))
    for injection in cfg.effects.injections:
        if injection.type != "tool_efficiency":
            continue
        if injection.config_id not in (None, config_id):
            continue
        factor = np.where(
            (md >= injection.from_md_m) & (md < injection.to_md_m),
            factor * injection.factor,
            factor,
        )
    return factor


def _kit_wear(
    w_start: float,
    wear: WearSpec,
    abrasivity: np.ndarray,
    wob: np.ndarray,
    torque: np.ndarray,
    omega: np.ndarray,
    impact_power_w: np.ndarray | None,
    rop: np.ndarray,
    dz: float,
    skip: np.ndarray,
) -> np.ndarray:
    """Wear at the start of every step and after the last one (eqs. C4, C6), length
    ``n + 1``.

    ``dw = k_w·I_abr·P_contact·Δt / E_ref`` with ``Δt = Δmd / v`` and
    ``P_contact = WOB·v + T_bit·ω + P_absorbed``. Steps without contact or without
    advance (``skip``, ``v <= 0``) add nothing.
    """
    power = wob * rop + torque * omega
    if impact_power_w is not None:
        power = power + impact_power_w
    with np.errstate(divide="ignore", invalid="ignore"):
        dt = np.where(rop > 0, dz / rop, 0.0)
    dw = np.where(
        skip | ~np.isfinite(power), 0.0, wear.k_w * abrasivity * power * dt / wear.e_ref_j
    )
    return w_start + np.concatenate([[0.0], np.cumsum(dw)])


def solve_steps(
    hole: Hole,
    rock: RockSamples,
    rig: RigConfig,
    model: InteractionModel,
    cfg: Scenario,
    commands: dict[str, np.ndarray],
    state: ConfigState,
) -> HoleSteps:
    """True quantities along one hole for given commands. Pure: ``state`` is only read."""
    eff = cfg.effects
    dz = cfg.engine.dz_m
    md = rock.md_m
    n = len(md)
    everything = slice(None)
    kit = model.name == "kit_v1"
    percussive = model.method != "rotary"
    mech = rig.actual
    string, feed = mech.string, mech.feed
    joints = axial.rod_joints(md, string.first_rod_length_m, string.rod_length_m)
    rods = 1 + joints
    in_void = rock.is_void.astype(bool) if eff.void.enabled else np.zeros(n, dtype=bool)
    omega = commands.get("rot_speed_rad_s")
    force_based = not _legacy_percussive(model)
    injected = _injected_efficiency(cfg, rig.config_id, md)

    # Axial force (eqs. A1 to A4). A force command is turned into a supply pressure with
    # the nominal mechanism; the actual mechanism decides what reaches the bit.
    m_eff = ch.string_mass_kg(mech, rods, md)
    if force_based:
        if "feed_force_n" in commands:
            nominal = rig.nominal.feed
            f_cyl = axial.cylinder_force_for_feed_n(
                commands["feed_force_n"], nominal.ratio, nominal.efficiency, nominal.loss_n
            )
            p_a_cmd = axial.supply_pressure_pa(
                f_cyl, nominal.return_pressure_pa, nominal.area_a_m2, nominal.area_b_m2
            )
        else:
            p_a_cmd = commands["feed_pressure_pa"]
        f_cyl = axial.cylinder_force_n(
            p_a_cmd, feed.return_pressure_pa, feed.area_a_m2, feed.area_b_m2
        )
        f_feed = axial.feed_force_n(f_cyl, feed.ratio, feed.efficiency, feed.loss_n)
        wob = axial.wob_n(
            axial.bit_force_n(
                f_feed, m_eff, hole.theta_deg, string.drag_n, 0.0, feed.includes_weight
            )
        )
    else:
        wob = np.full(n, np.nan)

    # Impact at the hammer and its way to the bit.
    e_blow = freq = eta_transfer = None
    legacy_contact = None
    if _legacy_percussive(model):  # eqs. P1, P2
        c = model.coefficients  # type: ignore[attr-defined]
        p_perc, p_feed = commands["percussion_pressure_pa"], commands["feed_pressure_pa"]
        e_blow = v0.blow_energy_j(p_perc, c)
        freq = v0.blow_freq_hz(p_perc, c)
        eta_transfer = v0.joint_transfer(joints, c)
        legacy_contact = v0.feed_match(p_feed, p_perc, c)
    elif percussive:  # eqs. W5, W2
        spec = mech.impact
        assert spec is not None
        p_perc = commands["percussion_pressure_pa"]
        e_blow = impact.blow_energy_j(p_perc, spec.energy_rated_j, spec.pressure_rated_pa)
        freq = impact.blow_freq_hz(p_perc, spec.freq_rated_hz, spec.pressure_rated_pa)
        rod_length = axial.string_length_m(rods, string.first_rod_length_m, string.rod_length_m, md)
        eta_transfer = impact.transfer_efficiency(
            rig.method, rod_length, joints, string.attenuation_per_m, string.joint_efficiency
        )

    def contact_at(wob_sel: np.ndarray, sel: Any) -> np.ndarray | None:
        """Contact efficiency: feed matching (eq. P2) or a function of the bit force (W3)."""
        if legacy_contact is not None:
            return legacy_contact[sel]
        if e_blow is None:
            return None
        spec = mech.impact
        assert spec is not None
        return impact.contact_efficiency(wob_sel, spec.contact_eta_max, spec.contact_force_ref_n)

    def absorbed_at(wob_sel: np.ndarray, sel: Any) -> np.ndarray | None:
        contact = contact_at(wob_sel, sel)
        if e_blow is None or eta_transfer is None or contact is None:
            return None
        return impact.absorbed_energy_j(e_blow[sel], eta_transfer[sel], contact)

    def load_at(wob_sel: np.ndarray, sel: Any) -> BitLoad:
        return BitLoad(
            wob_n=wob_sel,
            rot_speed_rad_s=0.0 if omega is None else omega[sel],
            impact_energy_j=absorbed_at(wob_sel, sel),
            impact_freq_hz=None if freq is None else freq[sel],
        )

    def solve(eta_wear: np.ndarray) -> tuple[np.ndarray, BitResponse, np.ndarray]:
        """Bit force, response and torque-limit flags for a wear efficiency."""

        def respond(wob_sel: np.ndarray, sel: Any) -> BitResponse:
            tool = ToolState(bit_d_m=rig.bit_d_m, eta_clear=1.0, eta_wear=eta_wear[sel])
            return model.respond(rock.subset(sel), load_at(wob_sel, sel), tool)

        # Torque limit (eq. H5): lower the bit force until the required torque equals
        # the available torque. Torque rises with the bit force, so bisection finds it.
        wob_now = wob
        response = respond(wob_now, everything)
        limited = np.zeros(n, dtype=bool)
        if eff.limits.enabled and omega is not None and force_based:
            t_avail = rig.limits.torque_avail_nm(omega)
            over = np.asarray(response.torque_req_nm) > t_avail
            if over.any():
                index = np.flatnonzero(over)
                low, high = np.zeros(len(index)), wob_now[index].copy()
                for _ in range(_BISECTION_STEPS):
                    mid = 0.5 * (low + high)
                    too_high = np.asarray(respond(mid, index).torque_req_nm) > t_avail[index]
                    high = np.where(too_high, mid, high)
                    low = np.where(too_high, low, mid)
                wob_now = wob_now.copy()
                wob_now[index] = low
                limited = over
                response = respond(wob_now, everything)
        return wob_now, response, limited

    def after_effects(response: BitResponse) -> np.ndarray:
        """Rate after fracture, void and the feed speed cap (docs/v0/PHYSICS.md §5)."""
        rate = np.array(response.rop_m_s, dtype=float)
        if eff.fracture.enabled:
            rate *= fx.fracture_pr_factor(rock.fracture_index, eff.fracture.pr_gain)
        rate = np.where(in_void, rig.limits.feed_speed_max_m_s, rate)
        return np.minimum(rate, rig.limits.feed_speed_max_m_s) if eff.limits.enabled else rate

    # Wear. simple_v0: eq. E1 over the abrasive metres, known before the response.
    # kit_v1: eqs. C4 to C6 depend on the response, so the wear along the hole is found
    # by fixed-point passes (the wear changes little over one hole).
    load_factor = eff.void.load_factor
    wear_on = eff.bit_wear.enabled
    if kit:
        wear_w = np.full(n, state.wear_w)
        wear_w_end = state.wear_w
        passes = _WEAR_PASSES if wear_on else 1
        for i in range(passes):
            eta_wear = np.exp(-mech.wear.k_eta * wear_w) * injected
            wob_now, response, torque_limited = solve(eta_wear)
            if not wear_on:
                break
            absorbed = absorbed_at(wob_now, everything)
            assert response.abrasivity is not None
            path = _kit_wear(
                state.wear_w,
                mech.wear,
                np.asarray(response.abrasivity, dtype=float),
                wob_now,
                np.asarray(response.torque_req_nm, dtype=float),
                np.zeros(n) if omega is None else omega,
                None if absorbed is None or freq is None else absorbed * freq,
                after_effects(response),
                dz,
                skip=in_void,
            )
            wear_w_end = float(path[-1])
            if i < passes - 1:  # the reported wear is the one the response was solved with
                wear_w = path[:-1]
    else:
        abrasive = fx.abrasive_metres(rock.abrasivity, dz, state.bit_abrasive_m, skip=in_void)
        if wear_on:
            eta_legacy = fx.wear_factor(abrasive, eff.bit_wear.w_max, eff.bit_wear.wear_length_m)
        else:
            eta_legacy = np.ones(n + 1)
        wear_w = 1.0 - eta_legacy[:-1]
        wear_w_end = float(1.0 - eta_legacy[-1])
        eta_wear = eta_legacy[:-1] * injected
        wob_now, response, torque_limited = solve(eta_wear)
    wob = wob_now
    torque = np.array(response.torque_req_nm, dtype=float)
    eta_contact = contact_at(wob, everything)
    e_abs = absorbed_at(wob, everything)

    # Channels that only the legacy models have (eqs. R4, P4, P5), before the void.
    aux: dict[str, np.ndarray] = {}
    if hasattr(model, "aux_channels"):
        tool = ToolState(bit_d_m=rig.bit_d_m, eta_clear=1.0, eta_wear=eta_wear)
        aux = model.aux_channels(rock, load_at(wob, everything), tool, commands)

    # Fracture, void and the feed speed limit (docs/v0/PHYSICS.md §5.1, §5.4).
    v_max = rig.limits.feed_speed_max_m_s
    uncapped = np.array(response.rop_m_s, dtype=float)
    if eff.fracture.enabled:
        uncapped *= fx.fracture_pr_factor(rock.fracture_index, eff.fracture.pr_gain)
    rop = after_effects(response)
    capped = (uncapped > v_max) & ~in_void if eff.limits.enabled else np.zeros(n, dtype=bool)
    wob = np.where(in_void, load_factor * wob, wob)
    torque = np.where(in_void, load_factor * torque, torque)
    if kit and e_abs is not None:
        e_abs = np.where(in_void, load_factor * e_abs, e_abs)  # the bit hardly meets rock
    limit_active = (torque_limited | capped) & ~in_void

    # Rod changes (§5.5): a pause at each connection, optionally steps without advance.
    rod_mask = np.zeros(n, dtype=bool)
    rod_starts = np.zeros(n, dtype=bool)
    if eff.rod_change.enabled and string.rod_length_m is not None:
        rod_mask, rod_starts = fx.rod_change_mask(joints, eff.rod_change.n_samples)
        rop = np.where(rod_mask, 0.0, rop)
    pause_s = rod_starts * eff.rod_change.time_s

    # True value of each measured channel.
    channels: dict[str, np.ndarray] = {}
    if force_based:
        p_a, p_b = ch.feed_pressures_pa(wob, feed, string.drag_n, m_eff, hole.theta_deg)
        channels["p_feed_A"] = np.where(torque_limited | in_void, p_a, p_a_cmd)
        channels["p_feed_B"] = p_b
        channels["p_rot_in"], channels["p_rot_out"] = ch.rotation_pressures_pa(
            torque, mech.rotation
        )
        assert omega is not None
        channels["rpm"] = units.rad_s_to_rpm(omega)
        channels.update(aux)
        if rig.method == "TH":
            assert freq is not None
            channels["p_perc"] = commands["percussion_pressure_pa"]
            channels["freq_hz"] = freq
        elif rig.method == "DTH":
            # The supply air drives the hammer: stored as an absolute pressure.
            channels["air_p"] = units.gauge_to_abs(commands["percussion_pressure_pa"])
    else:
        reduce = np.where(in_void, load_factor, 1.0)
        channels["p_perc"] = commands["percussion_pressure_pa"]
        channels["p_feed_A"] = commands["feed_pressure_pa"] * reduce
        channels["p_rot_in"] = aux["p_rot_in"] * reduce
        channels["p_damp"] = aux["p_damp"] * reduce

    state_index = np.zeros(n, dtype=int)
    if eff.collar.enabled:
        state_index[md < eff.collar.length_m] = _STATES.index(STATE_COLLAR)
    state_index[limit_active] = _STATES.index(STATE_LIMIT)
    state_index[rod_mask] = _STATES.index(STATE_ROD_CHANGE)

    return HoleSteps(
        md_m=md,
        rock=rock,
        rop_m_s=rop,
        wob_n=wob,
        torque_nm=torque,
        rot_speed_rad_s=omega,
        e_abs_j=e_abs,
        freq_hz=freq,
        eta_transfer=eta_transfer,
        eta_contact=eta_contact,
        eta_wear=eta_wear,
        wear_w=wear_w,
        wear_w_end=wear_w_end,
        params={k: np.asarray(v, dtype=float) for k, v in response.params.items()},
        channels=channels,
        limit_active=limit_active,
        in_void=in_void,
        rod_mask=rod_mask,
        rod_starts=rod_starts,
        pause_s=pause_s,
        joints=joints,
        state=state_index,
    )


def step_energy_j(steps: HoleSteps, dz_m: float) -> np.ndarray:
    """Energy that reaches the bit in each step (numerator of eq. S4).

    Axial, rotary and impact parts, each only where the model has it. NaN for steps
    without advance.
    """
    rop = steps.rop_m_s
    dt = step_time_s(rop, dz_m)
    energy = np.zeros(len(rop))
    if np.isfinite(steps.wob_n).any():
        energy += steps.wob_n * dz_m
    if steps.rot_speed_rad_s is not None and np.isfinite(steps.torque_nm).any():
        energy += steps.torque_nm * steps.rot_speed_rad_s * dt
    if steps.e_abs_j is not None and steps.freq_hz is not None:
        energy += steps.e_abs_j * steps.freq_hz * dt
    return np.where(rop > 0, energy, np.nan)


# ------------------------------------------------------------------ one hole: logging


def _runs(flags: np.ndarray) -> list[tuple[int, int]]:
    """Half-open index ranges of the runs of true values."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], flags, [False]]).astype(int)))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2], strict=True)]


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
    """Drill one hole: log rows, truth rows and events. Updates ``state``."""
    eff = cfg.effects
    dz = cfg.engine.dz_m
    n = max(1, round(hole.length_m / dz))
    md = (np.arange(n) + 0.5) * dz
    rock = grid.sample(hole.points(md), md)

    setpoints = {name: rig.control[name] for name in control_names(rig.method, rig.control)}
    commands = generate_controls(setpoints, md, dz, eff, rngs.controls, operator_factors)
    steps = solve_steps(hole, rock, rig, model, cfg, commands, state)
    rop = steps.rop_m_s

    # Time: drilling time of each step plus the pauses before it.
    dt = step_time_s(rop, dz)
    t_step_end = np.cumsum(dt + steps.pause_s)
    t_step_start = t_step_end - dt - steps.pause_s
    t0 = state.clock_s
    t_end = t0 + float(t_step_end[-1])

    # Depth intervals [from, to) (eq. L1).
    groups = RecordGroups.build(n, round(rig.logger.depth_interval_m / dz))
    from_md = groups.starts * dz
    to_md = (groups.starts + groups.counts) * dz
    mid_md = groups.mean(md)
    xyz = hole.points(mid_md)
    new_length = groups.sum(np.where(rop > 0, dz, 0.0))
    rop_true = interval_rate_m_s(new_length, groups.sum(dt))
    true_values = {"rop_m_s": rop_true}
    for name in ch.MEASURED_ORDER:
        if name in steps.channels:
            true_values[name] = groups.mean(steps.channels[name])
    fracture = groups.mean(rock.fracture_index)

    # Sensor model on the interval values. The gain is a property of the sensor and
    # applies with or without noise.
    truth_events: list[dict[str, Any]] = []
    gain = {name: rig.sensors[name].gain for name in true_values}
    if eff.sensor_noise.enabled:
        scale = 1.0 + eff.fracture.noise_gain * fracture if eff.fracture.enabled else 1.0
        sensed = apply_sensor(
            true_values,
            gain=gain,
            noise_scale={"p_rot_in": scale},
            cfg=eff.sensor_noise,
            rng=rngs.sensor,
        )
        measured = sensed.values
        for cause, flags in (("spike", sensed.spike), ("dropout", sensed.dropout)):
            for name, flag in flags.items():
                for i in np.flatnonzero(flag):
                    truth_events.append(
                        {
                            "md_start_m": from_md[i],
                            "md_end_m": to_md[i],
                            "type": "sensor_fault",
                            "cause": cause,
                            "channel": name,
                        }
                    )
    else:
        measured = {name: value * gain[name] for name, value in true_values.items()}

    rod_count = 1 + groups.max(steps.joints)
    derived = ch.derived_columns(rig, measured, hole.theta_deg, rod_count, mid_md, new_length)
    installed = [name for name in measured if name != "rop_m_s"]
    blank = np.column_stack([np.isnan(measured[name]) for name in measured])
    state_main = np.asarray(_STATES, dtype=object)[groups.mode(steps.state, len(_STATES))]
    calibration_missing = not (rig.logger.calib_wob and rig.logger.calib_torque)

    interval = pd.DataFrame(
        {
            "hole_id": hole.hole_id,
            "pass_id": PASS_ID,
            "from_md_m": from_md,
            "to_md_m": to_md,
            "config_id": rig.config_id,
            "run_id": state.run_id,
            "rod_count": rod_count,
            "e_m": xyz[:, 0],
            "n_m": xyz[:, 1],
            "u_m": xyz[:, 2],
            "t_valid_s": _valid_time_s(rig, new_length, measured["rop_m_s"]),
            "new_length_m": new_length,
            **{name: measured[name] for name in installed},
            "rop_m_s": measured["rop_m_s"],
            **derived,
            "n_samples": groups.counts,
            "missing_frac": blank.mean(axis=1),
            **({"state_main": state_main} if rig.logger.exports_state else {}),
            q.qfrac_column(q.QualityBit.CONTROL_INTERVENTION): groups.mean(steps.limit_active),
            q.qfrac_column(q.QualityBit.CALIBRATION_MISSING): float(calibration_missing),
        }
    )

    energy = step_energy_j(steps, dz)
    drilled_volume = rig.bit_area_m2 * new_length
    se_true = se_bin_pa(groups.sum(np.nan_to_num(energy)), drilled_volume)  # eq. S4
    unit_id = groups.mode(rock.unit_id, len(grid.unit_names))
    truth: dict[str, Any] = {
        "hole_id": hole.hole_id,
        "pass_id": PASS_ID,
        "from_md_m": from_md,
        "to_md_m": to_md,
        "unit_id": unit_id,
        "unit_name": np.asarray(grid.unit_names, dtype=object)[unit_id],
        "ucs_MPa": units.pa_to_mpa(groups.mean(rock.ucs_pa)),
        "abrasivity": groups.mean(rock.abrasivity),
        "fracture_index": fracture,
        "void_frac": groups.mean(rock.is_void),
        **{name: groups.mean(values) for name, values in steps.params.items()},
        "wob_true_N": groups.mean(steps.wob_n),
        "torque_bit_true_Nm": groups.mean(steps.torque_nm),
    }
    if steps.e_abs_j is not None:
        truth["e_abs_J"] = groups.mean(steps.e_abs_j)
        truth["eta_transfer"] = groups.mean(steps.eta_transfer)
        truth["eta_contact"] = groups.mean(steps.eta_contact)
    truth |= {
        "eta_clear": 1.0,
        "m_cut_kg": np.nan,  # no cuttings balance in the quasi-static engine
        "eta_wear": groups.mean(steps.eta_wear),
        "wear_w": groups.mean(steps.wear_w),
        "rop_true_m_s": rop_true,
        "se_true_MPa": units.pa_to_mpa(se_true),
        "state_true": state_main,
    }

    events = _controller_events(hole, steps, eff, dz, t0, t_step_start, t_step_end)
    truth_events = _geology_events(steps, grid, dz, model) + truth_events
    for event in truth_events:
        event |= {"hole_id": hole.hole_id, "pass_id": PASS_ID}

    # Carry the state to the next hole.
    abrasive_end = fx.abrasive_metres(rock.abrasivity, dz, state.bit_abrasive_m, skip=steps.in_void)
    state.bit_drilled_m += n * dz
    state.bit_abrasive_m = float(abrasive_end[-1])
    state.wear_w = steps.wear_w_end
    state.eta_wear = (
        float(np.exp(-rig.actual.wear.k_eta * steps.wear_w_end))
        if model.name == "kit_v1"
        else 1.0 - steps.wear_w_end
    )
    state.clock_s = t_end + cfg.engine.move_time_s
    state.holes_drilled += 1
    state.run_hole_first = state.run_hole_first or hole.hole_id
    state.run_hole_last = hole.hole_id
    return HoleOutput(
        interval=interval,
        interval_truth=pd.DataFrame(truth),
        events=events,
        truth_events=truth_events,
        t_start_s=t0,
        t_end_s=t_end,
        steps=steps,
    )


def _valid_time_s(rig: RigConfig, new_length_m: np.ndarray, rop_m_s: np.ndarray) -> np.ndarray:
    """Valid time of each interval as the logger knows it; blank in ``depth`` mode."""
    if rig.logger.log_mode == "depth":
        return np.full(len(new_length_m), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(rop_m_s > 0, new_length_m / rop_m_s, np.nan)


def _controller_events(
    hole: Hole,
    steps: HoleSteps,
    eff: Any,
    dz: float,
    t0: float,
    t_step_start: np.ndarray,
    t_step_end: np.ndarray,
) -> list[dict[str, Any]]:
    """Events that the controller knows: collaring, limits, rod changes, end of hole."""
    n = len(steps.md_m)
    events: list[dict[str, Any]] = []

    def add(kind: str, first: int, last: int, t_start: float, t_end: float, result: str) -> None:
        events.append(
            {
                "hole_id": hole.hole_id,
                "pass_id": PASS_ID,
                "t_start_s": t0 + t_start,
                "t_end_s": t0 + t_end,
                "md_start_m": first * dz,
                "md_end_m": last * dz,
                "type": kind,
                "source": "controller",
                "result": result,
            }
        )

    if eff.collar.enabled:
        last = min(n, max(1, round(eff.collar.length_m / dz)))
        add("collar", 0, last, t_step_start[0], t_step_end[last - 1], "")
    for first, last in _runs(steps.limit_active):
        add("limit", first, last, t_step_start[first], t_step_end[last - 1], "")
    for k in np.flatnonzero(steps.rod_starts):
        start = float(t_step_start[k])
        add("rod_change", k, k, start, start + float(steps.pause_s[k]), "rod_added")
    add("end", n, n, t_step_end[-1], t_step_end[-1], "planned_depth")
    events.sort(key=lambda e: (e["t_start_s"], e["md_start_m"]))
    return events


def _geology_events(
    steps: HoleSteps, grid: RockGrid, dz: float, model: InteractionModel
) -> list[dict[str, Any]]:
    """What only the simulator knows: unit boundaries, voids, losses at rod joints."""
    events: list[dict[str, Any]] = []
    unit = steps.rock.unit_id
    for k in np.flatnonzero(np.diff(unit) != 0) + 1:
        names = f"{grid.unit_names[unit[k - 1]]}>{grid.unit_names[unit[k]]}"
        events.append(
            {"md_start_m": k * dz, "md_end_m": k * dz, "type": "unit_boundary", "cause": names}
        )
    for first, last in _runs(steps.rock.is_void.astype(bool)):
        events.append({"md_start_m": first * dz, "md_end_m": last * dz, "type": "void"})
    if steps.eta_transfer is not None and model.method == "top_hammer":
        for k in np.flatnonzero(np.diff(steps.joints) > 0) + 1:
            events.append(
                {
                    "md_start_m": k * dz,
                    "md_end_m": k * dz,
                    "type": "rod_joint_loss",
                    "cause": "rod_joint",
                    "magnitude": float(steps.eta_transfer[k]),
                }
            )
    events.sort(key=lambda e: e["md_start_m"])
    return events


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


def _hole_table(cfg: Scenario, holes: list[Hole], times: dict[str, tuple[float, float]]) -> Any:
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
                "end_reason": "planned_depth" if hole.hole_id in times else None,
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
    interval: pd.DataFrame, rigs: list[RigConfig], surveyed_holes: set[str]
) -> pd.DataFrame:
    """Fill ``quality`` and the ``qfrac_*`` columns of a depth log.

    Bits 4, 16, 256 and 1024 follow from the measured columns (the checker uses the
    same rules); bits 32 and 128 come from the engine and are already in the frame.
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


def run_scenario(cfg: Scenario, keep_steps: bool = False) -> RunResult:
    """Build the rock grid, drill every hole configuration by configuration and collect
    the tables of the data contract.

    Rows are ordered by equipment configuration (scenario order), drilling order and
    depth. Each configuration has its own clock starting at zero, as if all rigs
    started together. ``keep_steps`` keeps the per-step arrays of every hole.
    """
    seeds = cfg.seeds
    rigs = cfg.rig_configs()
    holes = generate_holes(cfg.pattern, cfg.config_ids)
    check_holes_in_grid(holes, cfg.geology.grid)
    grid = build_grid(cfg.geology, _rng(seeds.geology, _STREAM_GEOLOGY))

    operators = list(dict.fromkeys(rig.operator_id for rig in rigs))
    operator_factors = {
        operator: draw_operator_factors(
            cfg.effects.control_variation.operator_cv, _rng(seeds.operation, _STREAM_OPERATOR, i)
        )
        for i, operator in enumerate(operators)
    }

    intervals: list[pd.DataFrame] = []
    truths: list[pd.DataFrame] = []
    events: list[dict[str, Any]] = []
    truth_events: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []
    run_truths: list[dict[str, Any]] = []
    times: dict[str, tuple[float, float]] = {}
    all_steps: dict[str, HoleSteps] = {}
    wear = cfg.effects.bit_wear
    for rig_index, rig in enumerate(rigs):
        model = make_model(rig, cfg)
        state = ConfigState(config_id=rig.config_id)
        if wear.enabled:
            state.bit_life_m = fx.draw_bit_life_m(
                wear, _rng(seeds.operation, _STREAM_RIG, rig_index)
            )
        rig_holes = sorted(
            (h for h in holes if h.config_id == rig.config_id), key=lambda h: h.order
        )
        for hole in rig_holes:
            rngs = HoleRngs.for_hole(seeds, hole.index)
            out = simulate_hole(
                hole, grid, rig, model, state, cfg, rngs, operator_factors[rig.operator_id]
            )
            intervals.append(out.interval)
            truths.append(out.interval_truth)
            events.extend(out.events)
            truth_events.extend(out.truth_events)
            times[hole.hole_id] = (out.t_start_s, out.t_end_s)
            if keep_steps:
                all_steps[hole.hole_id] = out.steps
            # A worn bit is replaced before the next hole (docs/v0/PHYSICS.md §5.2).
            if wear.enabled and state.bit_drilled_m > state.bit_life_m:
                run, run_truth = _finish_run(state, rig, "worn")
                runs.append(run)
                run_truths.append(run_truth)
                events.append(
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
                _replace_bit(state, cfg, rngs.bit)
        if state.run_hole_first is not None:
            run, run_truth = _finish_run(state, rig, "")
            runs.append(run)
            run_truths.append(run_truth)

    survey = plan_survey(holes)
    interval = pd.concat(intervals, ignore_index=True) if intervals else pd.DataFrame()
    if len(interval):
        interval = apply_quality(interval, rigs, set(survey["hole_id"]))
    event = pd.DataFrame(events)
    event.insert(0, "event_id", np.arange(1, len(event) + 1))
    event_truth = pd.DataFrame(truth_events)
    event_truth.insert(0, "event_id", np.arange(1, len(event_truth) + 1))

    log = {
        "rig_config": rig_config_table(rigs),
        "hole": _hole_table(cfg, holes, times),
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
    return RunResult(
        scenario=cfg,
        grid=grid,
        holes=holes,
        rig_configs=rigs,
        log={name: tables.conform(name, frame) for name, frame in log.items()},
        truth={name: tables.conform(name, frame) for name, frame in truth.items()},
        steps=all_steps,
    )
