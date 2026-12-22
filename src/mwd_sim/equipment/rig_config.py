"""Equipment configurations (``config_id``) and their limit regions (docs/EQUIPMENT.md §3, §4).

A configuration joins a published profile, a tool and the scenario settings. It keeps
two versions of the mechanism: the *nominal* one that the site knows (written to
``log/``) and the *actual* one that only the simulator knows (written to ``truth/``).
Values that specification sheets do not publish come from the per-method defaults in
``assumed_defaults.yaml`` and stay marked as assumed.

Three regions are intersected: equipment limits (profile, motor option), the
recommended region of the tool and the limits allowed on site (scenario). A setpoint
outside the intersection, or an empty intersection, is a configuration error.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import lru_cache
from importlib import resources
from math import inf
from typing import Any, Literal

import numpy as np
import yaml

from mwd_sim import units
from mwd_sim.config import EquipmentEntry, MechanismValues
from mwd_sim.equipment.profiles import (
    M3_S_PER_M3_MIN,
    EquipmentProfile,
    Method,
    MotorOption,
    get_profile,
    motor_options_for,
)
from mwd_sim.equipment.tools import TOOL_KIND, ToolSpec, air_table, get_tool
from mwd_sim.interaction.energy import area_m2
from mwd_sim.mechanics import axial

ASSUMED_SOURCE = "assumed default"
SCENARIO_ASSUMED_SOURCE = "scenario (assumed)"
SCENARIO_SOURCE = "scenario"
_REL_TOL = 1e-9


class EquipmentError(ValueError):
    """A configuration that violates a limit; the message names the limit and its source."""


# ------------------------------------------------------------------------ mechanism


@dataclass(frozen=True)
class FeedMechanism:
    """Feed cylinder and transmission (eqs. A1, A2)."""

    area_a_m2: float
    area_b_m2: float
    ratio: float
    efficiency: float
    loss_n: float
    return_pressure_pa: float
    includes_weight: bool
    speed_max_m_s: float


@dataclass(frozen=True)
class RotationDrive:
    """Rotation motor and gearing (eqs. H1, H2)."""

    disp_m3_per_rev: float
    ratio: float
    eff_mech: float
    eff_gear: float
    return_pressure_pa: float

    @property
    def torque_per_pa(self) -> float:
        """Head torque per unit of differential pressure (eq. H1)."""
        return self.disp_m3_per_rev * self.eff_mech * self.ratio * self.eff_gear / (2.0 * np.pi)


@dataclass(frozen=True)
class DrillString:
    """Rods or pipes below the feed. ``rod_length_m`` None = single pass."""

    first_rod_length_m: float | None
    rod_length_m: float | None
    rod_mass_kg_per_m: float
    bit_mass_kg: float
    hammer_mass_kg: float
    pipe_od_m: float
    attenuation_per_m: float
    joint_efficiency: float
    drag_n: float


@dataclass(frozen=True)
class ImpactSpec:
    """Rated point of the hammer and the contact efficiency (eqs. W1, W3, W5)."""

    energy_rated_j: float
    freq_rated_hz: float
    pressure_rated_pa: float
    contact_eta_max: float
    contact_force_ref_n: float


@dataclass(frozen=True)
class WearSpec:
    """Tool wear constants (eqs. C4, C5)."""

    k_w: float
    e_ref_j: float
    k_eta: float


@dataclass(frozen=True)
class Mechanism:
    feed: FeedMechanism
    rotation: RotationDrive
    string: DrillString
    impact: ImpactSpec | None
    wear: WearSpec


@dataclass(frozen=True)
class Dynamics:
    """Values that only the time-domain engine uses (docs/PHASE3.md, design 7). All of
    them are assumptions of a configuration."""

    moving_mass_kg: float  # eq. A6
    feed_tau_s: float  # eq. H6
    approach_speed_m_s: float
    retract_speed_m_s: float
    contact_stiffness_n_per_m: float  # eq. A5
    contact_damping_ratio: float
    rot_inertia_kgm2: float  # eq. H7
    rot_eff_vol: float
    idle_torque_nm: float
    rot_damping_nms: float
    wall_torque_nm_per_m: float
    # Flushing circuit (eqs. D1 to D9). Zero where a method does not have the medium.
    air_compressor_flow_m3_s: float = 0.0
    air_line_loss_pa: float = 0.0
    air_leak_m3_s: float = 0.0
    air_bypass_m3_s: float = 0.0
    air_hammer_flow_m3_s: float = 0.0  # at the rated pressure, without a consumption table
    air_nozzle_loss_pa: float = 0.0  # at the compressor flow
    water_flow_m3_s: float = 0.0
    water_pressure_pa: float = 0.0  # at the set flow
    # Cuttings (eqs. C1 to C3, C7, C8).
    cut_tau_s: float = 1.0
    cut_m_ref_kg: float = 1.0
    cut_capacity_kg_s: float = 0.0
    cut_torque_nm: float = 0.0


# --------------------------------------------------------------------------- limits


@dataclass(frozen=True)
class Bound:
    """One limit value with where it comes from."""

    value: float
    source: str


@dataclass(frozen=True)
class OperatingLimits:
    """Intersection of equipment limits, tool region and site limits."""

    feed_force_min_n: Bound | None = None
    feed_force_max_n: Bound | None = None
    rot_speed_min_rad_s: Bound | None = None
    rot_speed_max_rad_s: Bound | None = None
    torque_max_nm: Bound | None = None
    rot_power_max_w: Bound | None = None
    impact_pressure_min_pa: Bound | None = None
    impact_pressure_max_pa: Bound | None = None
    feed_speed_max_m_s: float = float("inf")

    def torque_avail_nm(self, rot_speed_rad_s: Any) -> np.ndarray:
        """Available torque (eq. H5): ``min(T_max, P_max / ω)``; infinite without limits."""
        omega = np.asarray(rot_speed_rad_s, dtype=float)
        avail = np.full(omega.shape, np.inf)
        if self.torque_max_nm is not None:
            avail = np.minimum(avail, self.torque_max_nm.value)
        if self.rot_power_max_w is not None:
            with np.errstate(divide="ignore"):
                avail = np.minimum(avail, self.rot_power_max_w.value / omega)
        return avail


@dataclass(frozen=True)
class SensorSpec:
    """Range and resolution (nominal) and gain (actual) of one channel."""

    range: tuple[float, float]
    resolution: float
    gain: float = 1.0
    source: str = ASSUMED_SOURCE
    assumed: bool = True
    # Sensor chain of the time-domain engine (eq. L2): actual values, truth only.
    offset: float = 0.0
    tau_s: float = 0.0
    delay_s: float = 0.0
    noise_cv: float | None = None  # None = effects.sensor_noise.noise_cv


# Channels that each method records in the time-domain engine, in the order of the
# sensor chain (the order in which the noise of a sample is drawn).
_COMMON_CHANNELS = ("p_feed_A", "p_feed_B", "p_rot_in", "p_rot_out", "rpm")
TIME_DOMAIN_CHANNELS: dict[str, tuple[str, ...]] = {
    "TH": (*_COMMON_CHANNELS, "p_perc", "freq_hz", "water_p", "water_q"),
    "DTH": (*_COMMON_CHANNELS, "air_p", "air_q_ref"),
    "ROTARY": (*_COMMON_CHANNELS, "air_p", "air_q_ref"),
}


@dataclass(frozen=True)
class LoggerSpec:
    log_mode: Literal["depth", "time+depth"]
    depth_interval_m: float
    exports_state: bool
    calib_wob: bool
    calib_torque: bool
    time_rate_hz: float | None = None


@dataclass(frozen=True)
class RigConfig:
    """One configuration version (config_id): nominal values go to log/, actual to truth/."""

    config_id: str
    rig_id: str
    boom_id: str | None
    operator_id: str
    method: Method
    profile: EquipmentProfile | None
    motor: MotorOption | None
    tool: ToolSpec | None
    bit_d_m: float
    bit_type: str | None
    nominal: Mechanism
    actual: Mechanism
    limits: OperatingLimits
    control: dict[str, float]  # setpoints in SI
    sensors: dict[str, SensorSpec]
    logger: LoggerSpec
    provenance: dict[str, dict[str, Any]] = field(default_factory=dict)  # value -> source, assumed
    entry: EquipmentEntry | None = None
    # Time-domain engine only: None in a quasi-static run.
    nominal_dyn: Dynamics | None = None
    actual_dyn: Dynamics | None = None
    tuning: dict[str, float] = field(default_factory=dict)  # controller and logger coefficients
    # Consumption table of a DTH hammer (pressures in Pa, flows in m³/s); None without one.
    air_table: tuple[tuple[float, ...], tuple[float, ...]] | None = None
    installed: tuple[str, ...] = ()  # channels of the time log and of the depth log made from it

    @property
    def time_domain(self) -> bool:
        return self.nominal_dyn is not None

    @property
    def kind(self) -> Literal["rotary", "percussive"]:
        return "rotary" if self.method == "ROTARY" else "percussive"

    @property
    def flushing(self) -> str:
        return "water" if self.method == "TH" else "air"

    @property
    def bit_area_m2(self) -> float:
        return area_m2(self.bit_d_m)  # eq. S1


# ------------------------------------------------------------------ assumed defaults


@lru_cache(maxsize=1)
def assumed_defaults() -> dict[str, Any]:
    """Contents of ``assumed_defaults.yaml``."""
    path = resources.files(__package__).joinpath("assumed_defaults.yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _merged_values(
    method: Method, entry: EquipmentEntry, profile: EquipmentProfile | None, time_domain: bool
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Nominal values, actual values and provenance by ``group.name``. The values of
    the time-domain engine are merged in only for that engine."""
    defaults = assumed_defaults()[method]
    time_defaults = defaults.get("time_domain", {}) if time_domain else {}
    nominal: dict[str, dict[str, Any]] = {}
    provenance: dict[str, dict[str, Any]] = {}
    for group in MechanismValues.model_fields:
        nominal[group] = {**defaults.get(group, {}), **time_defaults.get(group, {})}
        for name in nominal[group]:
            provenance[f"{group}.{name}"] = {"source": ASSUMED_SOURCE, "assumed": True}
    if profile is not None and method != "ROTARY":
        published = {
            "energy_rated_j": profile.impact_energy_rated_j,
            "freq_rated_hz": profile.impact_freq_hz,
            # Assumption: the rated point is at the highest percussion pressure (eq. W5).
            "pressure_rated_bar": None
            if profile.impact_pressure_max_pa is None
            else float(units.pa_to_bar(profile.impact_pressure_max_pa)),
        }
        for name, value in published.items():
            if value is not None:
                nominal["impact"][name] = value
                provenance[f"impact.{name}"] = {"source": profile.source, "assumed": False}
        if "pressure_rated_bar" in nominal["impact"] and published["pressure_rated_bar"]:
            provenance["impact.pressure_rated_bar"] = {
                "source": f"{profile.source} (rated point assumed at the maximum pressure)",
                "assumed": True,
            }
    if time_domain and profile is not None and profile.air_flow_m3_s is not None:
        if "compressor_flow_m3_per_min" in nominal["air"]:
            nominal["air"]["compressor_flow_m3_per_min"] = profile.air_flow_m3_s / M3_S_PER_M3_MIN
            provenance["air.compressor_flow_m3_per_min"] = {
                "source": profile.source,
                "assumed": False,
            }
    overrides = entry.assumed.model_dump(exclude_none=True)
    for group, values in overrides.items():
        for name, value in values.items():
            nominal[group][name] = value
            provenance[f"{group}.{name}"] = {"source": SCENARIO_ASSUMED_SOURCE, "assumed": True}
    actual = {group: dict(values) for group, values in nominal.items()}
    for group, values in entry.actual.model_dump(exclude_none=True).items():
        actual[group].update(values)
    return nominal, actual, provenance


def _mechanism(
    values: dict[str, dict[str, Any]], entry: EquipmentEntry, require_impact: bool
) -> Mechanism:
    feed, rotation, string = values["feed"], values["rotation"], values["string"]
    impact, wear = values["impact"], values["wear"]
    impact_spec = None
    if entry.method != "ROTARY":
        missing = [
            name
            for name in ("energy_rated_j", "freq_rated_hz", "pressure_rated_bar")
            if name not in impact
        ]
        if missing and require_impact:
            raise EquipmentError(
                f"the rated point of the hammer is incomplete: give assumed.impact.{missing[0]} "
                "(the profile does not publish it)"
            )
        impact_spec = (
            None
            if missing
            else ImpactSpec(
                energy_rated_j=impact["energy_rated_j"],
                freq_rated_hz=impact["freq_rated_hz"],
                pressure_rated_pa=float(units.bar_to_pa(impact["pressure_rated_bar"])),
                contact_eta_max=impact["contact_eta_max"],
                contact_force_ref_n=float(units.kn_to_n(impact["contact_force_ref_kn"])),
            )
        )
    rod = entry.string.rod_length_m
    first = entry.string.first_rod_length_m
    if rod is None and first is not None:
        raise EquipmentError("string.first_rod_length_m needs string.rod_length_m")
    return Mechanism(
        feed=FeedMechanism(
            area_a_m2=feed["area_a_m2"],
            area_b_m2=feed["area_b_m2"],
            ratio=feed["ratio"],
            efficiency=feed["efficiency"],
            loss_n=float(units.kn_to_n(feed["loss_kn"])),
            return_pressure_pa=float(units.bar_to_pa(feed["return_pressure_bar"])),
            includes_weight=bool(feed["includes_weight"]),
            speed_max_m_s=float(units.m_per_min_to_m_per_s(feed["speed_max_m_per_min"])),
        ),
        rotation=RotationDrive(
            disp_m3_per_rev=rotation["disp_m3_per_rev"],
            ratio=rotation["ratio"],
            eff_mech=rotation["eff_mech"],
            eff_gear=rotation["eff_gear"],
            return_pressure_pa=float(units.bar_to_pa(rotation["return_pressure_bar"])),
        ),
        string=DrillString(
            first_rod_length_m=None if rod is None else (first if first is not None else rod),
            rod_length_m=rod,
            rod_mass_kg_per_m=string["rod_mass_kg_per_m"],
            bit_mass_kg=string["bit_mass_kg"],
            hammer_mass_kg=string["hammer_mass_kg"],
            pipe_od_m=float(units.mm_to_m(string["pipe_od_mm"])),
            attenuation_per_m=string["attenuation_per_m"],
            joint_efficiency=string["joint_efficiency"],
            drag_n=float(units.kn_to_n(string["drag_kn"])),
        ),
        impact=impact_spec,
        wear=WearSpec(k_w=wear["k_w"], e_ref_j=wear["e_ref_mj"] * 1.0e6, k_eta=wear["k_eta"]),
    )


def _dynamics(values: dict[str, dict[str, Any]]) -> Dynamics:
    feed, contact = values["feed"], values["contact"]
    rotation, string = values["rotation"], values["string"]
    air, water = values["air"], values["water"]
    cuttings = values["cuttings"]
    per_min = M3_S_PER_M3_MIN
    return Dynamics(
        moving_mass_kg=feed["moving_mass_kg"],
        feed_tau_s=feed["tau_s"],
        approach_speed_m_s=float(units.m_per_min_to_m_per_s(feed["approach_speed_m_per_min"])),
        retract_speed_m_s=float(units.m_per_min_to_m_per_s(feed["retract_speed_m_per_min"])),
        contact_stiffness_n_per_m=float(units.kn_to_n(contact["stiffness_kn_per_mm"])) * 1.0e3,
        contact_damping_ratio=contact["damping_ratio"],
        rot_inertia_kgm2=rotation["inertia_kgm2"],
        rot_eff_vol=rotation["eff_vol"],
        idle_torque_nm=rotation["idle_torque_nm"],
        rot_damping_nms=rotation["damping_nms"],
        wall_torque_nm_per_m=string["wall_torque_nm_per_m"],
        air_compressor_flow_m3_s=air.get("compressor_flow_m3_per_min", 0.0) * per_min,
        air_line_loss_pa=float(units.bar_to_pa(air.get("line_loss_bar", 0.0))),
        air_leak_m3_s=air.get("leak_m3_per_min", 0.0) * per_min,
        air_bypass_m3_s=air.get("bypass_m3_per_min", 0.0) * per_min,
        air_hammer_flow_m3_s=air.get("hammer_flow_m3_per_min", 0.0) * per_min,
        air_nozzle_loss_pa=float(units.bar_to_pa(air.get("nozzle_loss_bar", 0.0))),
        water_flow_m3_s=water.get("flow_l_per_min", 0.0) * float(units.M3_S_PER_L_MIN),
        water_pressure_pa=float(units.bar_to_pa(water.get("pressure_bar", 0.0))),
        cut_tau_s=cuttings["tau_clear_s"],
        cut_m_ref_kg=cuttings["m_ref_kg"],
        cut_capacity_kg_s=cuttings["capacity_kg_per_s"],
        cut_torque_nm=cuttings["torque_debris_nm"],
    )


# ----------------------------------------------------------------------- limit checks


def _fmt(value: float, unit: str) -> str:
    scale = {"kN": 1e-3, "rpm": units.S_PER_MIN / units.RAD_PER_REV, "bar": 1e-5, "mm": 1e3}
    return f"{value * scale.get(unit, 1.0):.6g} {unit}"


def _narrow_max(name: str, unit: str, equipment: Bound | None, site: float | None) -> Bound | None:
    """Upper bound from the equipment limit and a site limit that may only narrow it."""
    if site is None:
        return equipment
    if equipment is not None and site > equipment.value * (1 + _REL_TOL):
        raise EquipmentError(
            f"limits: the site limit for {name} ({_fmt(site, unit)}) exceeds the equipment "
            f"limit {_fmt(equipment.value, unit)} (source: {equipment.source}); site limits can "
            "only narrow the equipment limits"
        )
    return Bound(site, SCENARIO_SOURCE)


def _tighter(a: Bound | None, b: Bound | None, upper: bool) -> Bound | None:
    if a is None or b is None:
        return a or b
    if upper:
        return a if a.value <= b.value else b
    return a if a.value >= b.value else b


def _check_window(
    what: str, unit: str, value: float | None, low: Bound | None, high: Bound | None
) -> None:
    """Raise unless ``low <= value <= high``; an empty window is an error by itself."""
    if low is not None and high is not None and low.value > high.value * (1 + _REL_TOL):
        raise EquipmentError(
            f"{what}: the allowed region is empty: at least {_fmt(low.value, unit)} "
            f"(source: {low.source}) but at most {_fmt(high.value, unit)} (source: {high.source})"
        )
    if value is None:
        return
    if high is not None and value > high.value * (1 + _REL_TOL):
        raise EquipmentError(
            f"{what} {_fmt(value, unit)} is above the limit {_fmt(high.value, unit)} "
            f"(source: {high.source})"
        )
    if low is not None and value < low.value * (1 - _REL_TOL):
        raise EquipmentError(
            f"{what} {_fmt(value, unit)} is below the limit {_fmt(low.value, unit)} "
            f"(source: {low.source})"
        )


def _check_hole_diameter(
    bit_d_m: float, profile: EquipmentProfile | None, tool: ToolSpec | None
) -> None:
    low: Bound | None = None
    high: Bound | None = None
    if profile is not None:
        low = Bound(profile.hole_d_range_m[0], f"profile {profile.profile}, {profile.source}")
        high = Bound(profile.hole_d_range_m[1], f"profile {profile.profile}, {profile.source}")
    if tool is not None:
        source = f"tool {tool.tool_id}, {tool.source}"
        low = _tighter(low, Bound(tool.size_range_m[0], source), upper=False)
        high = _tighter(high, Bound(tool.size_range_m[1], source), upper=True)
    _check_window("tool.bit_d_mm: hole diameter", "mm", bit_d_m, low, high)


def nominal_feed_force_n(feed: FeedMechanism, supply_pressure_pa: float) -> float:
    """Feed force for a supply pressure (eqs. A1, A2) with the return pressure at its set value."""
    cylinder = supply_pressure_pa * feed.area_a_m2 - feed.return_pressure_pa * feed.area_b_m2
    return feed.ratio * feed.efficiency * cylinder - feed.loss_n


SETTINGS: tuple[str, ...] = ("feed_pressure_pa", "omega_rad_s", "percussion_pressure_pa")


def setting_window(rig: RigConfig) -> dict[str, tuple[float, float]]:
    """Bounds of the settings that an operator changes while drilling (docs/PHASE4.md,
    design 5), in SI units: the feed supply pressure, the rotation speed command and,
    for a percussive method, the percussion (or supply air) pressure.

    The feed bounds are the feed force limits as supply pressures of the nominal
    mechanism (eqs. A1, A2 inverted). A side without a limit is 0 or infinite.
    """
    limits, feed = rig.limits, rig.nominal.feed

    def feed_pa(bound: Bound | None, default: float) -> float:
        if bound is None:
            return default
        cylinder = axial.cylinder_force_for_feed_n(
            bound.value, feed.ratio, feed.efficiency, feed.loss_n
        )
        return float(
            axial.supply_pressure_pa(
                cylinder, feed.return_pressure_pa, feed.area_a_m2, feed.area_b_m2
            )
        )

    def value(bound: Bound | None, default: float) -> float:
        return default if bound is None else bound.value

    window = {
        "feed_pressure_pa": (
            feed_pa(limits.feed_force_min_n, 0.0),
            feed_pa(limits.feed_force_max_n, inf),
        ),
        "omega_rad_s": (
            value(limits.rot_speed_min_rad_s, 0.0),
            value(limits.rot_speed_max_rad_s, inf),
        ),
    }
    if rig.method != "ROTARY":
        window["percussion_pressure_pa"] = (
            value(limits.impact_pressure_min_pa, 0.0),
            value(limits.impact_pressure_max_pa, inf),
        )
    return window


def resolve_rig_config(
    entry: EquipmentEntry,
    model: Literal["kit_v1", "simple_v0"] = "kit_v1",
    depth_interval_m: float = 0.05,
    time_rate_hz: float | None = None,
) -> RigConfig:
    """Build the configuration for an equipment entry and check its limit region.

    Raises ``EquipmentError`` naming the violated limit and its source.
    """
    method = entry.method
    try:
        profile = get_profile(entry.profile, method) if entry.profile is not None else None
    except ValueError as error:
        raise EquipmentError(f"profile: {error}") from error
    try:
        tool = get_tool(entry.tool.id) if entry.tool.id is not None else None
    except ValueError as error:
        raise EquipmentError(f"tool.id: {error}") from error
    if tool is not None and tool.kind != TOOL_KIND[method]:
        raise EquipmentError(
            f"tool.id: '{tool.tool_id}' is a {tool.kind}, which does not fit method {method}"
        )

    motor: MotorOption | None = None
    if entry.motor is not None:
        bundles = motor_options_for(entry.profile or "")
        if entry.motor not in bundles:
            raise EquipmentError(
                f"motor: '{entry.motor}' is not an option of profile '{entry.profile}' "
                f"(data/motor_options.csv lists {sorted(bundles)})"
            )
        motor = bundles[entry.motor]

    bit_d_m = float(units.mm_to_m(entry.tool.bit_d_mm))
    _check_hole_diameter(bit_d_m, profile, tool)

    time_domain = time_rate_hz is not None
    nominal_values, actual_values, provenance = _merged_values(method, entry, profile, time_domain)
    # simple_v0 carries its own hammer coefficients (eq. P1) and needs no rated point.
    nominal = _mechanism(nominal_values, entry, require_impact=model == "kit_v1")
    actual = _mechanism(actual_values, entry, require_impact=model == "kit_v1")

    # Equipment limits: the profile, with torque and speed replaced together by a motor bundle.
    def from_profile(value: float | None) -> Bound | None:
        if profile is None or value is None:
            return None
        return Bound(value, f"profile {profile.profile}, {profile.source}")

    eq_feed = from_profile(profile.feed_force_max_n if profile else None)
    eq_speed = from_profile(profile.rot_speed_max_rad_s if profile else None)
    eq_torque = from_profile(profile.torque_max_nm if profile else None)
    eq_power = from_profile(profile.rot_power_max_w if profile else None)
    if motor is not None:
        source = f"motor option {motor.motor}, {motor.source}"
        eq_speed = Bound(motor.rot_speed_max_rad_s, source)
        eq_torque = Bound(motor.torque_max_nm, source)

    site = entry.limits
    feed_max = _narrow_max(
        "feed force",
        "kN",
        eq_feed,
        None if site.feed_force_max_kn is None else float(units.kn_to_n(site.feed_force_max_kn)),
    )
    speed_max = _narrow_max(
        "rotation speed",
        "rpm",
        eq_speed,
        None if site.rpm_max is None else float(units.rpm_to_rad_s(site.rpm_max)),
    )
    torque_max = _narrow_max("torque", "N·m", eq_torque, site.torque_max_nm)
    feed_min: Bound | None = None
    speed_min: Bound | None = None
    if tool is not None:
        source = f"tool {tool.tool_id}, {tool.source}"
        if tool.wob_range_n is not None:
            feed_min = Bound(tool.wob_range_n[0], source)
            feed_max = _tighter(feed_max, Bound(tool.wob_range_n[1], source), upper=True)
        if tool.rot_speed_range_rad_s is not None:
            speed_min = Bound(tool.rot_speed_range_rad_s[0], source)
            speed_max = _tighter(
                speed_max, Bound(tool.rot_speed_range_rad_s[1], source), upper=True
            )

    # Simultaneous power (eq. H5) needs a torque limit: P_max / ω diverges at low speed.
    if torque_max is None and (profile is not None or model == "kit_v1"):
        where = f"profile {profile.profile} does not publish one" if profile else "no profile"
        raise EquipmentError(
            f"limits.torque_max_nm is required: {where}, and the available torque "
            "min(T_max, P_max/ω) of eq. H5 has no bound at low speed without it"
        )

    control: dict[str, float] = {}
    c = entry.control
    if c.feed_force_kn is not None:
        control["feed_force_n"] = float(units.kn_to_n(c.feed_force_kn))
        feed_force = control["feed_force_n"]
    else:
        control["feed_pressure_pa"] = float(units.bar_to_pa(c.feed_pressure_bar))
        feed_force = nominal_feed_force_n(nominal.feed, control["feed_pressure_pa"])
    if c.rpm is not None:
        control["rot_speed_rad_s"] = float(units.rpm_to_rad_s(c.rpm))
    impact_min: Bound | None = None
    impact_max: Bound | None = None
    if c.percussion_pressure_bar is not None:
        control["percussion_pressure_pa"] = float(units.bar_to_pa(c.percussion_pressure_bar))
        if method == "TH":
            impact_max = from_profile(profile.impact_pressure_max_pa if profile else None)
            impact_min = from_profile(profile.impact_pressure_min_pa if profile else None)
        else:  # DTH hammers run on the compressor supply
            impact_max = from_profile(profile.air_pressure_pa if profile else None)
        impact_max = _narrow_max(
            "percussion pressure",
            "bar",
            impact_max,
            None
            if site.percussion_pressure_max_bar is None
            else float(units.bar_to_pa(site.percussion_pressure_max_bar)),
        )
    if c.rop_m_per_min is not None:
        control["rop_m_s"] = float(units.m_per_min_to_m_per_s(c.rop_m_per_min))
    if c.rot_pressure_bar is not None:
        control["rot_pressure_pa"] = float(units.bar_to_pa(c.rot_pressure_bar))

    # A legacy percussive model takes the feed as a pressure only; there is no force to check.
    legacy_percussive = model == "simple_v0" and method != "ROTARY"
    feed_field = "feed_force_kn" if c.feed_force_kn is not None else "feed_pressure_bar"
    _check_window(
        f"control.{feed_field}: feed force",
        "kN",
        None if legacy_percussive else feed_force,
        feed_min,
        feed_max,
    )
    _check_window(
        "control.rpm: rotation speed", "rpm", control.get("rot_speed_rad_s"), speed_min, speed_max
    )
    _check_window(
        "control.percussion_pressure_bar: percussion pressure",
        "bar",
        control.get("percussion_pressure_pa"),
        impact_min,
        impact_max,
    )

    feed_speed_max = nominal.feed.speed_max_m_s
    if site.feed_speed_max_m_per_min is not None:
        feed_speed_max = float(units.m_per_min_to_m_per_s(site.feed_speed_max_m_per_min))
        nominal = replace(nominal, feed=replace(nominal.feed, speed_max_m_s=feed_speed_max))
        actual = replace(actual, feed=replace(actual.feed, speed_max_m_s=feed_speed_max))
        provenance["feed.speed_max_m_per_min"] = {"source": SCENARIO_SOURCE, "assumed": False}

    limits = OperatingLimits(
        feed_force_min_n=feed_min,
        feed_force_max_n=feed_max,
        rot_speed_min_rad_s=speed_min,
        rot_speed_max_rad_s=speed_max,
        torque_max_nm=torque_max,
        rot_power_max_w=eq_power,
        impact_pressure_min_pa=impact_min,
        impact_pressure_max_pa=impact_max,
        feed_speed_max_m_s=feed_speed_max,
    )

    sensor_defaults = dict(assumed_defaults()["sensors"])
    nominal_dyn = actual_dyn = None
    tuning: dict[str, float] = {}
    if time_domain:
        sensor_defaults |= assumed_defaults()[method]["time_domain"]["sensors"]
        nominal_dyn, actual_dyn = _dynamics(nominal_values), _dynamics(actual_values)
        for name in ("approach_speed_m_s", "retract_speed_m_s"):
            if getattr(nominal_dyn, name) > feed_speed_max * (1 + _REL_TOL):
                raise EquipmentError(
                    f"assumed.feed.{name.replace('_m_s', '_m_per_min')} "
                    f"({getattr(nominal_dyn, name) * 60:g} m/min) is above the feed speed "
                    f"limit ({feed_speed_max * 60:g} m/min)"
                )
        tuning = {k: float(v) for k, v in assumed_defaults()[method]["control"].items()}
        unknown = sorted(set(c.tuning) - set(tuning))
        if unknown:
            raise EquipmentError(
                f"control.tuning has unknown coefficients {unknown}; valid: {sorted(tuning)}"
            )
        tuning |= {k: float(v) for k, v in c.tuning.items()}
    unknown = sorted(set(entry.sensors.gain) - set(sensor_defaults))
    if unknown:
        valid = sorted(k for k in sensor_defaults if k != "assumed")
        raise EquipmentError(f"sensors.gain has unknown channels {unknown}; valid: {valid}")
    sensors = {
        channel: SensorSpec(
            range=(float(spec["range"][0]), float(spec["range"][1])),
            resolution=float(spec["resolution"]),
            gain=entry.sensors.gain.get(channel, 1.0),
        )
        for channel, spec in sensor_defaults.items()
        if channel != "assumed"
    }
    installed: tuple[str, ...] = ()
    hammer_table = None
    if time_domain:
        sensors, installed = _sensor_chains(entry, sensors)
        if actual.string.pipe_od_m >= bit_d_m:  # eq. D5 needs an annulus
            raise EquipmentError(
                f"string.pipe_od_mm ({actual.string.pipe_od_m * 1000:g} mm) must be smaller "
                f"than tool.bit_d_mm ({bit_d_m * 1000:g} mm): no annulus for the return flow"
            )
        if method == "DTH" and entry.tool.id is not None:
            hammer_table = air_table(entry.tool.id)
    return RigConfig(
        config_id=entry.config_id,
        rig_id=entry.rig_id or entry.config_id,
        boom_id=entry.boom_id,
        operator_id=entry.operator_id,
        method=method,
        profile=profile,
        motor=motor,
        tool=tool,
        bit_d_m=bit_d_m,
        bit_type=entry.tool.bit_type or (tool.variant or tool.kind if tool else None),
        nominal=nominal,
        actual=actual,
        limits=limits,
        control=control,
        sensors=sensors,
        logger=LoggerSpec(
            log_mode=entry.logger.log_mode,
            depth_interval_m=entry.logger.depth_interval_m or depth_interval_m,
            exports_state=entry.logger.exports_state,
            calib_wob=entry.sensors.calib_wob,
            calib_torque=entry.sensors.calib_torque,
            time_rate_hz=time_rate_hz,
        ),
        provenance=provenance,
        entry=entry,
        nominal_dyn=nominal_dyn,
        actual_dyn=actual_dyn,
        tuning=tuning,
        air_table=hammer_table,
        installed=installed,
    )


def _sensor_chains(
    entry: EquipmentEntry, sensors: dict[str, SensorSpec]
) -> tuple[dict[str, SensorSpec], tuple[str, ...]]:
    """Sensor chains (eq. L2) and installed channels of a time-domain configuration."""
    made = TIME_DOMAIN_CHANNELS[entry.method]
    given = entry.sensors
    for name in ("offset", "tau_s", "delay_s", "noise_cv", "range"):
        valid = (*made, "md_m") if name == "range" else made
        unknown = sorted(set(getattr(given, name)) - set(valid))
        if unknown:
            raise EquipmentError(
                f"sensors.{name} has channels {unknown} that method {entry.method} does not "
                f"record; valid: {list(valid)}"
            )
    installed = made if given.installed is None else tuple(given.installed)
    unknown = sorted(set(installed) - set(made))
    if unknown:
        raise EquipmentError(
            f"sensors.installed has channels {unknown} that method {entry.method} does not "
            f"record; valid: {list(made)}"
        )
    chain = assumed_defaults()[entry.method]["time_domain"]["sensor_chain"]
    out = dict(sensors)
    for name in made:
        out[name] = replace(
            sensors[name],
            offset=given.offset.get(name, 0.0),
            tau_s=given.tau_s.get(name, float(chain["tau_s"])),
            delay_s=given.delay_s.get(name, float(chain["delay_s"])),
            noise_cv=given.noise_cv.get(name),
        )
    for name, (low, high) in given.range.items():
        out[name] = replace(out[name], range=(float(low), float(high)), source=SCENARIO_SOURCE)
    # Keep the order of the chain, whatever the order in the scenario.
    return out, tuple(name for name in made if name in installed)
