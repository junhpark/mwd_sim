"""Equipment profiles: published limits of a rig and drilling method (docs/EQUIPMENT.md §1).

The values come from ``data/equipment.csv``, ``data/profile_details.csv`` and
``data/motor_options.csv``. An empty cell means "not published" and becomes ``None``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal

from mwd_sim import units
from mwd_sim.data import load_table

Method = Literal["TH", "DTH", "ROTARY"]
M3_S_PER_M3_MIN = 1.0 / 60.0


def _number(text: str) -> float | None:
    return float(text) if text.strip() else None


def _scaled(text: str, scale: float) -> float | None:
    value = _number(text)
    return None if value is None else value * scale


@dataclass(frozen=True)
class ProfileDetail:
    """One further published value of a profile, in the unit of the source."""

    item: str
    value: float
    unit: str
    source: str
    notes: str


@dataclass(frozen=True)
class MotorOption:
    """A rotation motor option. Torque and speed limit come as one bundle
    (docs/EQUIPMENT.md §3, rule 2)."""

    unit: str
    motor: str
    torque_max_nm: float
    torque_ref_pa: float
    rot_speed_max_rad_s: float
    source: str
    notes: str


@dataclass(frozen=True)
class EquipmentProfile:
    """Published limits of one rig and method. ``None`` = not published."""

    profile: str
    method: Method
    hole_d_range_m: tuple[float, float]
    feed_force_max_n: float | None
    rot_speed_max_rad_s: float | None
    torque_max_nm: float | None
    impact_power_w: float | None
    impact_freq_hz: float | None
    impact_pressure_max_pa: float | None
    air_flow_m3_s: float | None
    air_pressure_pa: float | None
    source: str
    notes: str
    details: dict[str, ProfileDetail] = field(default_factory=dict, compare=False)

    @property
    def key(self) -> tuple[str, str]:
        return self.profile, self.method

    def detail(self, item: str) -> ProfileDetail | None:
        return self.details.get(item)

    @property
    def rot_power_max_w(self) -> float | None:
        """Published rotation power, the ``P_max`` of eq. H5."""
        detail = self.detail("rot_power")
        return None if detail is None else detail.value * 1.0e3

    @property
    def impact_pressure_min_pa(self) -> float | None:
        detail = self.detail("impact_p_min")
        return None if detail is None else float(units.bar_to_pa(detail.value))

    @property
    def impact_energy_rated_j(self) -> float | None:
        """Energy per blow at the rated point (eq. W1), where power and frequency are published."""
        if self.impact_power_w is None or self.impact_freq_hz is None:
            return None
        return self.impact_power_w / self.impact_freq_hz


@lru_cache(maxsize=1)
def load_profiles() -> dict[tuple[str, str], EquipmentProfile]:
    """All profiles keyed by ``(profile, method)``."""
    details: dict[tuple[str, str], dict[str, ProfileDetail]] = {}
    for row in load_table("profile_details"):
        details.setdefault((row["profile"], row["method"]), {})[row["item"]] = ProfileDetail(
            item=row["item"],
            value=float(row["value"]),
            unit=row["unit"],
            source=row["source"],
            notes=row["notes"],
        )
    profiles: dict[tuple[str, str], EquipmentProfile] = {}
    for row in load_table("equipment"):
        key = (row["profile"], row["method"])
        profiles[key] = EquipmentProfile(
            profile=row["profile"],
            method=row["method"],  # type: ignore[arg-type]
            hole_d_range_m=(
                float(units.mm_to_m(float(row["hole_min_mm"]))),
                float(units.mm_to_m(float(row["hole_max_mm"]))),
            ),
            feed_force_max_n=_scaled(row["feed_or_pulldown_kN"], units.N_PER_KN),
            rot_speed_max_rad_s=_scaled(row["rpm_max"], units.RAD_PER_REV / units.S_PER_MIN),
            torque_max_nm=_number(row["torque_Nm"]),
            impact_power_w=_scaled(row["impact_kW"], 1.0e3),
            impact_freq_hz=_number(row["impact_Hz"]),
            impact_pressure_max_pa=_scaled(row["impact_max_bar"], units.PA_PER_BAR),
            air_flow_m3_s=_scaled(row["air_m3_min"], M3_S_PER_M3_MIN),
            air_pressure_pa=_scaled(row["air_bar"], units.PA_PER_BAR),
            source=row["source"],
            notes=row["notes"],
            details=details.get(key, {}),
        )
    return profiles


def profile_names() -> list[str]:
    return sorted({name for name, _ in load_profiles()})


def get_profile(profile: str, method: str) -> EquipmentProfile:
    """Profile for a name and method; the error lists what exists."""
    profiles = load_profiles()
    if (profile, method) in profiles:
        return profiles[(profile, method)]
    methods = sorted(m for name, m in profiles if name == profile)
    if methods:
        raise ValueError(
            f"profile '{profile}' has no method '{method}' (data/equipment.csv lists {methods})"
        )
    raise ValueError(f"unknown profile '{profile}'; data/equipment.csv lists {profile_names()}")


@lru_cache(maxsize=1)
def load_motor_options() -> dict[str, dict[str, MotorOption]]:
    """Motor option bundles by rock-drill unit and motor name."""
    options: dict[str, dict[str, MotorOption]] = {}
    for row in load_table("motor_options"):
        options.setdefault(row["unit"], {})[row["motor"]] = MotorOption(
            unit=row["unit"],
            motor=row["motor"],
            torque_max_nm=float(row["torque_Nm"]),
            torque_ref_pa=float(units.bar_to_pa(float(row["torque_ref_bar"]))),
            rot_speed_max_rad_s=float(units.rpm_to_rad_s(float(row["rpm_max"]))),
            source=row["source"],
            notes=row["notes"],
        )
    return options


def motor_options_for(profile: str) -> dict[str, MotorOption]:
    """Motor bundles of the rock drill that a profile carries (matched by unit name)."""
    for unit, bundles in load_motor_options().items():
        if unit in profile.split("_"):
            return bundles
    return {}
