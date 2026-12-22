"""Scenario schema (pydantic v2) and YAML loader.

Schema 2 follows docs/ARCHITECTURE.md §9. Schema 1 files (docs/v0/ARCHITECTURE.md
§5) are validated with the schema 1 models and converted when read: ``dip_deg``
becomes ``θ = 90° − dip_deg`` and ``rigs`` become equipment entries without a
profile, run with ``interaction.model: simple_v0``.

Field names carry unit suffixes; values are converted to SI inside the engine and
the equipment layer, not here.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from mwd_sim.conventions import theta_from_dip, wrap_azimuth

if TYPE_CHECKING:
    from mwd_sim.equipment.rig_config import RigConfig

Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]

PositiveFloat = Annotated[float, Field(gt=0)]
NonNegativeFloat = Annotated[float, Field(ge=0)]
UnitFraction = Annotated[float, Field(ge=0, le=1)]
Probability = Annotated[float, Field(ge=0, le=1)]

ROTARY_CHANNELS = ("pr_m_per_min", "feed_force_kn", "rpm", "torque_nm", "air_pressure_bar")
PERCUSSIVE_CHANNELS = (
    "pr_m_per_min",
    "percussion_pressure_bar",
    "feed_pressure_bar",
    "rotation_pressure_bar",
    "damping_pressure_bar",
)
DEFAULT_INTERVAL_M = {"rotary": 0.1, "percussive": 0.02}  # schema 1 defaults
SCHEMA_VERSION = 2
NonNegativeInt = Annotated[int, Field(ge=0)]
Method = Literal["TH", "DTH", "ROTARY"]

# Schema 1 channel name -> contract channel (docs/DATA_CONTRACT.md §8).
V1_CHANNEL_MAP = {
    "pr_m_per_min": "rop_m_s",
    "feed_force_kn": "p_feed_A",
    "rpm": "rpm",
    "torque_nm": "p_rot_in",
    "air_pressure_bar": "air_p",
    "percussion_pressure_bar": "p_perc",
    "feed_pressure_bar": "p_feed_A",
    "rotation_pressure_bar": "p_rot_in",
    "damping_pressure_bar": "p_damp",
}

_RATIO_TOL = 1e-6


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


def _check_positive(values: tuple[float, ...], name: str) -> None:
    if any(v <= 0 for v in values):
        raise ValueError(f"{name} must be positive in every component, got {values}")


def _check_gain_keys(gain: dict[str, float], channels: tuple[str, ...]) -> None:
    unknown = sorted(set(gain) - set(channels))
    if unknown:
        raise ValueError(f"sensor_gain has unknown channels {unknown}; valid: {list(channels)}")
    bad = {k: v for k, v in gain.items() if v <= 0}
    if bad:
        raise ValueError(f"sensor_gain values must be positive, got {bad}")


# --------------------------------------------------------------------------- geology


class GridConfig(_Model):
    origin_m: Vec3 = (0.0, 0.0, 0.0)
    size_m: Vec3
    cell_m: Vec3

    @model_validator(mode="after")
    def _check(self) -> GridConfig:
        _check_positive(self.size_m, "size_m")
        _check_positive(self.cell_m, "cell_m")
        for axis, size, cell in zip("xyz", self.size_m, self.cell_m, strict=True):
            n = size / cell
            if abs(n - round(n)) > _RATIO_TOL * max(1.0, n):
                raise ValueError(
                    f"size_m must be a multiple of cell_m along {axis} (size {size}, cell {cell})"
                )
        return self

    @property
    def shape(self) -> tuple[int, int, int]:
        nx, ny, nz = (round(s / c) for s, c in zip(self.size_m, self.cell_m, strict=True))
        return nx, ny, nz

    @property
    def top_z_m(self) -> float:
        return self.origin_m[2] + self.size_m[2]


class UnitCoefficients(_Model):
    """Model coefficients given directly for a rock unit (docs/PHYSICS.md §9.3).

    A value given here replaces the default mapping from rock strength.
    """

    f0_kn: NonNegativeFloat | None = None
    f_ref_kn: PositiveFloat | None = None
    k_cut_mpa: PositiveFloat | None = None
    s_break_mpa: PositiveFloat | None = None
    e_threshold_j: NonNegativeFloat | None = None


class UnitConfig(_Model):
    rock_class: Literal["soft", "medium", "hard"] = Field(alias="class")
    ucs_mean_mpa: PositiveFloat
    ucs_cv: NonNegativeFloat = 0.2
    abrasivity: UnitFraction = 0.4
    fracture_index: UnitFraction = 0.0
    density_kg_m3: PositiveFloat = 2700.0  # mass of the cuttings (eq. C1); time domain only
    coefficients: UnitCoefficients = UnitCoefficients()


class LayerConfig(_Model):
    unit: str
    thickness_m: PositiveFloat | None = None


class LayeringConfig(_Model):
    ref_point_m: Vec2
    dip_deg: Annotated[float, Field(ge=0, lt=90)] = 0.0
    dip_dir_deg: float = 0.0
    undulation_m: NonNegativeFloat = 0.0
    undulation_corr_len_m: PositiveFloat = 10.0
    sequence: Annotated[list[LayerConfig], Field(min_length=1)]


class UcsFieldConfig(_Model):
    corr_len_m: Vec3 = (10.0, 10.0, 2.0)

    @model_validator(mode="after")
    def _check(self) -> UcsFieldConfig:
        _check_positive(self.corr_len_m, "corr_len_m")
        return self


class FractureZoneConfig(_Model):
    type: Literal["fracture_zone"]
    point_m: Vec3
    strike_deg: float
    dip_deg: Annotated[float, Field(ge=0, le=90)]
    thickness_m: PositiveFloat
    ucs_factor: Annotated[float, Field(gt=0, le=1)] = 0.5
    fracture_index: UnitFraction = 0.8


class VoidConfig(_Model):
    type: Literal["void"]
    center_m: Vec3
    radii_m: Vec3

    @model_validator(mode="after")
    def _check(self) -> VoidConfig:
        _check_positive(self.radii_m, "radii_m")
        return self


class JointConfig(_Model):
    """A finite joint plane: a disc placed analytically (eqs. G3, G4). Open without a
    filling, the hole crosses an opening of the aperture; filled, the rock strength is
    multiplied by ``strength_factor`` over the aperture. Time-domain engine only."""

    type: Literal["joint"]
    center_m: Vec3
    strike_deg: float
    dip_deg: Annotated[float, Field(ge=0, le=90)]
    radius_m: PositiveFloat
    aperture_m: NonNegativeFloat = 0.0
    filling: str | None = None
    strength_factor: PositiveFloat = 1.0


class ThinLayerConfig(_Model):
    """A layer thinner than the grid, placed analytically: the hole drills the named
    rock unit over the apparent thickness. Time-domain engine only."""

    type: Literal["thin_layer"]
    point_m: Vec3
    strike_deg: float
    dip_deg: Annotated[float, Field(ge=0, le=90)]
    thickness_m: PositiveFloat
    unit: str


ANALYTIC_FEATURES = ("joint", "thin_layer")
FeatureConfig = Annotated[
    FractureZoneConfig | VoidConfig | JointConfig | ThinLayerConfig, Field(discriminator="type")
]


class GeologyConfig(_Model):
    grid: GridConfig
    units: Annotated[dict[str, UnitConfig], Field(min_length=1)]
    layering: LayeringConfig
    ucs_field: UcsFieldConfig = UcsFieldConfig()
    features: list[FeatureConfig] = []

    @model_validator(mode="after")
    def _check(self) -> GeologyConfig:
        sequence = self.layering.sequence
        for i, layer in enumerate(sequence):
            if layer.unit not in self.units:
                raise ValueError(
                    f"layering.sequence[{i}].unit '{layer.unit}' is not defined in units "
                    f"{sorted(self.units)}"
                )
        for i, feature in enumerate(self.features):
            if isinstance(feature, ThinLayerConfig) and feature.unit not in self.units:
                raise ValueError(
                    f"features[{i}].unit '{feature.unit}' is not defined in units "
                    f"{sorted(self.units)}"
                )
        for i, layer in enumerate(sequence[:-1]):
            if layer.thickness_m is None:
                raise ValueError(
                    f"layering.sequence[{i}].thickness_m is required "
                    "(only the last layer extends to the bottom of the domain)"
                )
        total = sum(layer.thickness_m or 0.0 for layer in sequence[:-1])
        height = self.grid.size_m[2]
        if total >= height:
            raise ValueError(
                f"layering.sequence: thicknesses above the last layer sum to {total} m at "
                f"ref_point_m, which does not fit in the domain height {height} m"
            )
        for axis, ref, origin, size in zip(
            "xy", self.layering.ref_point_m, self.grid.origin_m, self.grid.size_m, strict=False
        ):
            if not origin <= ref <= origin + size:
                raise ValueError(
                    f"layering.ref_point_m {axis}={ref} is outside the grid "
                    f"[{origin}, {origin + size}]"
                )
        return self

    @property
    def unit_names(self) -> tuple[str, ...]:
        return tuple(self.units)


# ------------------------------------------------------------------- rigs (schema 1)


class RotarySetpoints(_Model):
    feed_force_kn: PositiveFloat
    rpm: PositiveFloat


class RotaryLimits(_Model):
    torque_max_nm: PositiveFloat | None = None
    max_feed_speed_m_per_min: PositiveFloat = 5.0


class RotaryRigConfig(_Model):
    id: str
    kind: Literal["rotary"]
    operator_id: str = "OP1"
    bit_diameter_mm: PositiveFloat
    rod_length_m: PositiveFloat | None = None  # multi-pass drilling; None = single pass
    setpoints: RotarySetpoints
    limits: RotaryLimits = RotaryLimits()
    pr_scale: PositiveFloat = 1.0
    torque_c1: NonNegativeFloat = 0.04
    torque_c2: NonNegativeFloat = 1.0
    air_pressure0_bar: NonNegativeFloat = 3.0
    air_k_bar_per_m_per_min: NonNegativeFloat = 0.5
    sensor_gain: dict[str, float] = {}

    @model_validator(mode="after")
    def _check(self) -> RotaryRigConfig:
        _check_gain_keys(self.sensor_gain, ROTARY_CHANNELS)
        return self


class PercussiveSetpoints(_Model):
    percussion_pressure_bar: PositiveFloat
    feed_pressure_bar: PositiveFloat


class PercussiveLimits(_Model):
    max_feed_speed_m_per_min: PositiveFloat = 6.0


class PercussiveRigConfig(_Model):
    id: str
    kind: Literal["percussive"]
    hammer: Literal["top", "dth"] = "top"
    operator_id: str = "OP1"
    bit_diameter_mm: PositiveFloat
    rod_length_m: PositiveFloat = 3.66
    setpoints: PercussiveSetpoints
    limits: PercussiveLimits = PercussiveLimits()
    # eq. P1
    blow_energy_ref_j: PositiveFloat = 300.0
    blow_freq_ref_hz: PositiveFloat = 60.0
    pressure_ref_bar: PositiveFloat = 200.0
    # eq. P2
    efficiency0: Annotated[float, Field(gt=0, le=1)] = 0.70
    joint_loss: Annotated[float, Field(ge=0, lt=1)] = 0.04
    feed_ratio_opt: PositiveFloat = 0.40
    feed_match_width: PositiveFloat = 0.35
    # eq. P3
    k_se: PositiveFloat = 1.6
    # eq. P4
    rotation_p0_bar: NonNegativeFloat = 30.0
    rotation_c_feed: NonNegativeFloat = 0.25
    rotation_c_pr_bar: NonNegativeFloat = 8.0
    rotation_c_fracture_bar: NonNegativeFloat = 25.0
    # eq. P5
    damping_p0_bar: NonNegativeFloat = 20.0
    damping_d_feed: NonNegativeFloat = 0.5
    damping_d_pr_bar: NonNegativeFloat = 6.0
    pr_ref_m_per_min: PositiveFloat = 2.0
    sensor_gain: dict[str, float] = {}

    @model_validator(mode="after")
    def _check(self) -> PercussiveRigConfig:
        _check_gain_keys(self.sensor_gain, PERCUSSIVE_CHANNELS)
        return self


RigConfigV1 = Annotated[RotaryRigConfig | PercussiveRigConfig, Field(discriminator="kind")]


# --------------------------------------------------------------------------- pattern

Assignment = Literal["round_robin", "by_row", "by_block"]
Azimuth = Annotated[float, Field(ge=-360, le=720)]


class _BenchGridBase(_Model):
    type: Literal["bench_grid"]
    first_collar_m: Vec3
    rows: Annotated[int, Field(ge=1)]  # along north
    cols: Annotated[int, Field(ge=1)]  # along east
    burden_m: PositiveFloat  # row spacing (north)
    spacing_m: PositiveFloat  # hole spacing within a row (east)
    staggered: bool = False
    hole_length_m: PositiveFloat
    assignment: Assignment = "round_robin"


class _FaceParallelBase(_Model):
    type: Literal["face_parallel"]
    face_origin_m: Vec3
    width_m: NonNegativeFloat
    height_m: NonNegativeFloat
    n_horizontal: Annotated[int, Field(ge=1)]
    n_vertical: Annotated[int, Field(ge=1)]
    hole_length_m: PositiveFloat
    assignment: Assignment = "round_robin"


class BenchGridPatternV1(_BenchGridBase):
    dip_deg: Annotated[float, Field(gt=0, le=90)] = 90.0  # below horizontal, 90 = vertical
    azimuth_deg: float = 0.0


class FaceParallelPatternV1(_FaceParallelBase):
    dip_deg: Annotated[float, Field(gt=-90, lt=90)] = 0.0  # below horizontal
    azimuth_deg: float = 0.0


class BenchGridPattern(_BenchGridBase):
    theta_deg: Annotated[float, Field(ge=0, lt=90)] = 0.0  # from vertical down
    az_deg: Azimuth = 0.0


class FaceParallelPattern(_FaceParallelBase):
    theta_deg: Annotated[float, Field(gt=0, lt=180)] = 90.0  # from vertical down
    az_deg: Azimuth = 0.0


class HoleSpec(_Model):
    hole_id: str | None = None
    collar_m: Vec3
    theta_deg: Annotated[float, Field(ge=0, le=180)] = 0.0
    az_deg: Azimuth = 0.0
    length_m: PositiveFloat
    config_id: str | None = None  # None = first equipment entry


class HoleListPattern(_Model):
    """Explicit holes, each with its own attitude and equipment configuration."""

    type: Literal["hole_list"]
    holes: Annotated[list[HoleSpec], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self) -> HoleListPattern:
        ids = [hole.hole_id for hole in self.holes if hole.hole_id is not None]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"holes: duplicate hole_id {duplicates}")
        return self


class FanPattern(_Model):
    """Fan (ring) holes: from one point, in one plane, at several angles.

    The plane holds the horizontal direction ``plane_az_deg`` and, with
    ``plane_tilt_deg`` 0, the vertical. ``angles_deg`` are measured in the plane from
    its downward direction towards ``plane_az_deg``: 0 is down, 90 along
    ``plane_az_deg``, 180 up, negative values the other side. The tilt leans the plane
    from the vertical towards the azimuth ``plane_az_deg + 90``.
    """

    type: Literal["fan"]
    collar_m: Vec3
    plane_az_deg: Azimuth = 90.0
    plane_tilt_deg: Annotated[float, Field(gt=-90, lt=90)] = 0.0
    angles_deg: Annotated[list[Annotated[float, Field(ge=-180, le=180)]], Field(min_length=1)]
    hole_length_m: PositiveFloat | None = None
    lengths_m: list[PositiveFloat] | None = None
    assignment: Assignment = "round_robin"

    @model_validator(mode="after")
    def _check(self) -> FanPattern:
        if (self.hole_length_m is None) == (self.lengths_m is None):
            raise ValueError("give either hole_length_m or lengths_m")
        if self.lengths_m is not None and len(self.lengths_m) != len(self.angles_deg):
            raise ValueError("lengths_m needs one length per angle of angles_deg")
        return self


PatternConfigV1 = Annotated[BenchGridPatternV1 | FaceParallelPatternV1, Field(discriminator="type")]
PatternConfig = Annotated[
    BenchGridPattern | FaceParallelPattern | HoleListPattern | FanPattern,
    Field(discriminator="type"),
]


# --------------------------------------------------------------------------- effects


class ControlVariationConfig(_Model):
    """Eq. E2 (docs/v0/PHYSICS.md §5.3)."""

    enabled: bool = True
    theta_per_m: PositiveFloat = 1.0
    sigma_frac: NonNegativeFloat = 0.05  # fraction of the setpoint per sqrt(m)
    operator_cv: NonNegativeFloat = 0.03  # spread of the per-operator setpoint factor


class CollarConfig(_Model):
    enabled: bool = True
    length_m: PositiveFloat = 0.5
    start_fraction: UnitFraction = 0.5


class FractureEffectConfig(_Model):
    enabled: bool = True
    pr_gain: NonNegativeFloat = 0.5  # a_f
    noise_gain: NonNegativeFloat = 2.0


class VoidEffectConfig(_Model):
    enabled: bool = True
    load_factor: UnitFraction = 0.1


class BitWearConfig(_Model):
    """Bit wear and replacement.

    ``w_max`` and ``wear_length_m`` belong to eq. E1 (``simple_v0``,
    docs/v0/PHYSICS.md §5.2). ``kit_v1`` integrates eqs. C4 to C6 with the tool
    constants of the equipment configuration. Both replace the bit between holes once
    the drilled length exceeds its life.
    """

    enabled: bool = True
    w_max: Annotated[float, Field(ge=0, lt=1)] = 0.35
    wear_length_m: PositiveFloat = 300.0  # L_w
    bit_life_m: PositiveFloat = 1500.0
    bit_life_spread: Annotated[float, Field(ge=0, lt=1)] = 0.2


class LimitsEffectConfig(_Model):
    enabled: bool = True


class RodChangeConfig(_Model):
    """Rod connections: a pause of ``time_s`` at each connection depth.

    ``n_samples`` simulation steps after each connection are logged without advance
    (schema 1 behaviour, docs/v0/PHYSICS.md §5.5). Schema 2 defaults to none.
    """

    enabled: bool = True
    n_samples: NonNegativeInt = 0
    time_s: NonNegativeFloat = 60.0


class RodChangeConfigV1(RodChangeConfig):
    n_samples: Annotated[int, Field(ge=1)] = 3


class SensorNoiseConfig(_Model):
    enabled: bool = True
    noise_cv: NonNegativeFloat = 0.05
    p_dropout: Probability = 0.002
    p_spike: Probability = 0.001
    spike_min: PositiveFloat = 10.0
    spike_max: PositiveFloat = 100.0

    @model_validator(mode="after")
    def _check(self) -> SensorNoiseConfig:
        if self.spike_max < self.spike_min:
            raise ValueError("spike_max must not be smaller than spike_min")
        return self


class ToolEfficiencyInjection(_Model):
    """Multiplier of the tool efficiency over a depth range (virtual experiment T03)."""

    type: Literal["tool_efficiency"]
    from_md_m: NonNegativeFloat
    to_md_m: PositiveFloat
    factor: Annotated[float, Field(gt=0, le=1)]
    config_id: str | None = None  # None = every configuration

    @model_validator(mode="after")
    def _check(self) -> ToolEfficiencyInjection:
        if self.to_md_m <= self.from_md_m:
            raise ValueError("to_md_m must be larger than from_md_m")
        return self


class _TimeInjection(_Model):
    """An injected cause over a depth range of the time-domain engine. ``hole_id`` and
    ``config_id`` narrow it; without them it applies to every hole."""

    from_md_m: NonNegativeFloat
    to_md_m: PositiveFloat
    config_id: str | None = None
    hole_id: str | None = None

    @model_validator(mode="after")
    def _check_range(self) -> _TimeInjection:
        if self.to_md_m <= self.from_md_m:
            raise ValueError("to_md_m must be larger than from_md_m")
        return self

    def applies(self, config_id: str, hole_id: str) -> bool:
        return self.config_id in (None, config_id) and self.hole_id in (None, hole_id)


class SupplyDropInjection(_TimeInjection):
    """The compressor delivers a share of its flow (virtual experiment T06)."""

    type: Literal["supply_drop"]
    factor: Annotated[float, Field(gt=0, le=1)]


class WaterHeadInjection(_TimeInjection):
    """Water stands in the hole: back pressure on the hammer exhaust (eq. D2)."""

    type: Literal["water_head"]
    head_m: PositiveFloat


class ClearingCapacityInjection(_TimeInjection):
    """The return flow carries out a share of what it could (eq. C7; virtual
    experiment T07)."""

    type: Literal["clearing_capacity"]
    factor: NonNegativeFloat


# Channels with a sensor chain in the time-domain engine (the depth has its own fault).
FREEZABLE_CHANNELS = (
    "p_feed_A",
    "p_feed_B",
    "p_rot_in",
    "p_rot_out",
    "rpm",
    "p_perc",
    "freq_hz",
    "water_p",
    "water_q",
    "air_p",
    "air_q_ref",
)


class _FaultInjection(_Model):
    """A fault of the measurement that starts when the bit reaches a depth and lasts a
    time (virtual experiment T08). Time-domain engine only."""

    at_md_m: NonNegativeFloat
    duration_s: PositiveFloat
    config_id: str | None = None
    hole_id: str | None = None

    def applies(self, config_id: str, hole_id: str) -> bool:
        return self.config_id in (None, config_id) and self.hole_id in (None, hole_id)


class SensorFrozenInjection(_FaultInjection):
    """A channel keeps the value it had when the fault started."""

    type: Literal["sensor_frozen"]
    channel: str

    @field_validator("channel")
    @classmethod
    def _known_channel(cls, value: str) -> str:
        if value not in FREEZABLE_CHANNELS:
            raise ValueError(f"must be one of {list(FREEZABLE_CHANNELS)}")
        return value


class DepthJumpInjection(_FaultInjection):
    """The depth sensor reads ``size_m`` more (or less) than the bit position."""

    type: Literal["depth_jump"]
    size_m: float

    @field_validator("size_m")
    @classmethod
    def _not_zero(cls, value: float) -> float:
        if value == 0.0:
            raise ValueError("must not be zero")
        return value


InjectionConfig = Annotated[
    ToolEfficiencyInjection
    | SupplyDropInjection
    | WaterHeadInjection
    | ClearingCapacityInjection
    | SensorFrozenInjection
    | DepthJumpInjection,
    Field(discriminator="type"),
]
# Injections that the quasi-static engine applies as well.
QUASI_STATIC_INJECTIONS = frozenset({"tool_efficiency"})

_TOGGLES = (
    "control_variation",
    "collar",
    "fracture",
    "void",
    "bit_wear",
    "limits",
    "rod_change",
    "sensor_noise",
    "cuttings",
    "deviation",
)


class CuttingsEffectConfig(_Model):
    """Cuttings balance of the time-domain engine (eqs. C1 to C3, C7, C8). Switched
    off, the clearing efficiency is 1 and the cuttings add no torque."""

    enabled: bool = True


class DeviationConfig(_Model):
    """Deviation of the true hole path from the plan (docs/PHYSICS.md §12): a direction
    error at the collar and a bend at a constant rate, both drawn per hole from the
    operation seed. Off by default: the true path is the plan."""

    enabled: bool = False
    collar_sigma_deg: NonNegativeFloat = 0.5
    bend_sigma_deg_per_m: NonNegativeFloat = 0.03
    station_m: PositiveFloat = 1.0  # spacing of the stations of the true path


class MeasuredSurveyConfig(_Model):
    """A survey of every hole after drilling: ``survey`` rows of version ``measured``."""

    enabled: bool = False
    station_m: PositiveFloat = 3.0
    sigma_deg: NonNegativeFloat = 0.1  # error of a station reading, across the hole


class SurveyConfig(_Model):
    measured: MeasuredSurveyConfig = MeasuredSurveyConfig()


ABORT_REASONS = ("stopped", "fault", "data_loss")


class ActionConfig(_Model):
    """One step of the operating script: what the operator does when the hole reaches
    a depth (docs/PHASE3.md, design 6). Time-domain engine only."""

    type: Literal["flush_only", "stop", "abort", "reenter"]
    hole_id: str | None = None
    config_id: str | None = None
    at_md_m: NonNegativeFloat
    duration_s: PositiveFloat | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def _check(self) -> ActionConfig:
        if self.hole_id is None and self.config_id is None:
            raise ValueError("an action needs hole_id or config_id")
        if self.type in ("flush_only", "stop") and self.duration_s is None:
            raise ValueError(f"an action of type {self.type} needs duration_s")
        if self.type == "abort" and self.reason not in ABORT_REASONS:
            raise ValueError(f"reason of an abort must be one of {list(ABORT_REASONS)}")
        return self

    def applies(self, config_id: str, hole_id: str) -> bool:
        return self.config_id in (None, config_id) and self.hole_id in (None, hole_id)


COMMAND_TYPES = ("set", "mode", "flush_only", "stop", "reenter", "abort")
# Fields that each type of command takes besides hole_id, t_s and type.
_COMMAND_FIELDS: dict[str, tuple[str, ...]] = {
    "set": ("feed_pressure_bar", "rpm", "percussion_pressure_bar"),
    "mode": ("mode", "rop_m_per_min", "rot_pressure_bar"),
    "flush_only": ("duration_s",),
    "stop": ("duration_s",),
    "reenter": (),
    "abort": ("reason",),
}


class CommandConfig(_Model):
    """One command of the operator at a time on the clock of its hole (docs/PHASE4.md,
    design 5): what manual control records and what a re-run plays back. ``t_s`` counts
    from the start of the hole; the command takes effect at the first controller period
    at or after it. Time-domain engine only.

    - ``set``: new settings of the feed supply pressure, the rotation speed command and
      the percussion (or supply air) pressure; they replace the planned commands from
      then on and are cut to the operating limits.
    - ``mode``: another control mode, with its target where the mode needs one.
    - ``flush_only``, ``stop``, ``reenter``, ``abort``: as the actions by depth.
    """

    hole_id: str
    t_s: NonNegativeFloat
    type: Literal["set", "mode", "flush_only", "stop", "reenter", "abort"]
    feed_pressure_bar: PositiveFloat | None = None
    rpm: PositiveFloat | None = None
    percussion_pressure_bar: PositiveFloat | None = None
    mode: Literal["const_feed_force", "const_rop", "const_rpm", "rot_pressure_feed"] | None = None
    rop_m_per_min: PositiveFloat | None = None
    rot_pressure_bar: PositiveFloat | None = None
    duration_s: PositiveFloat | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def _check(self) -> CommandConfig:
        allowed = _COMMAND_FIELDS[self.type]
        given = [
            name
            for names in _COMMAND_FIELDS.values()
            for name in names
            if getattr(self, name) is not None
        ]
        extra = sorted(set(given) - set(allowed))
        if extra:
            raise ValueError(f"a command of type {self.type} does not take {extra}")
        if self.type == "set" and not given:
            raise ValueError(f"a command of type set needs one of {list(allowed)}")
        if self.type == "mode" and self.mode is None:
            raise ValueError("a command of type mode needs mode")
        if self.type in ("flush_only", "stop") and self.duration_s is None:
            raise ValueError(f"a command of type {self.type} needs duration_s")
        if self.type == "abort" and self.reason not in ABORT_REASONS:
            raise ValueError(f"reason of an abort must be one of {list(ABORT_REASONS)}")
        return self

    def values(self) -> dict[str, float]:
        """The numbers of the command in SI units, by the names that the engine uses."""
        from mwd_sim import units

        pairs = (
            ("feed_pressure_pa", self.feed_pressure_bar, units.bar_to_pa),
            ("omega_rad_s", self.rpm, units.rpm_to_rad_s),
            ("percussion_pressure_pa", self.percussion_pressure_bar, units.bar_to_pa),
            ("rop_m_s", self.rop_m_per_min, units.m_per_min_to_m_per_s),
            ("rot_pressure_pa", self.rot_pressure_bar, units.bar_to_pa),
            ("duration_s", self.duration_s, float),
        )
        return {name: float(convert(value)) for name, value, convert in pairs if value is not None}


class OperationConfig(_Model):
    actions: list[ActionConfig] = []
    commands: list[CommandConfig] = []


class EffectsConfig(_Model):
    control_variation: ControlVariationConfig = ControlVariationConfig()
    collar: CollarConfig = CollarConfig()
    fracture: FractureEffectConfig = FractureEffectConfig()
    void: VoidEffectConfig = VoidEffectConfig()
    bit_wear: BitWearConfig = BitWearConfig()
    limits: LimitsEffectConfig = LimitsEffectConfig()
    rod_change: RodChangeConfig = RodChangeConfig()
    sensor_noise: SensorNoiseConfig = SensorNoiseConfig()
    cuttings: CuttingsEffectConfig = CuttingsEffectConfig()
    deviation: DeviationConfig = DeviationConfig()
    injections: list[InjectionConfig] = []

    @classmethod
    def all_disabled(cls) -> EffectsConfig:
        """Effects config with every effect switched off."""
        return cls(**{name: {"enabled": False} for name in _TOGGLES})


class EffectsConfigV1(_Model):
    control_variation: ControlVariationConfig = ControlVariationConfig()
    collar: CollarConfig = CollarConfig()
    fracture: FractureEffectConfig = FractureEffectConfig()
    void: VoidEffectConfig = VoidEffectConfig()
    bit_wear: BitWearConfig = BitWearConfig()
    limits: LimitsEffectConfig = LimitsEffectConfig()
    rod_change: RodChangeConfigV1 = RodChangeConfigV1()
    sensor_noise: SensorNoiseConfig = SensorNoiseConfig()


# ------------------------------------------------------------------ equipment (schema 2)


class ToolEntry(_Model):
    id: str | None = None  # row of data/tools.csv; None = no recommended region
    bit_d_mm: PositiveFloat
    bit_type: str | None = None


ControlMode = Literal["const_feed_force", "const_rop", "const_rpm", "rot_pressure_feed"]
# Fields of equipment[].control that only the time-domain engine uses.
CONTROL_TIME_FIELDS = ("rop_m_per_min", "rot_pressure_bar", "tuning")


class ControlEntry(_Model):
    """Setpoints. Give the feed either as a force or as the supply pressure.

    ``mode``, ``rop_m_per_min``, ``rot_pressure_bar`` and ``tuning`` belong to the
    time-domain engine (docs/PHASE3.md, work item 6). ``tuning`` replaces coefficients of
    the ``control`` section of ``equipment/assumed_defaults.yaml``.
    """

    mode: ControlMode = "const_feed_force"
    feed_force_kn: PositiveFloat | None = None
    feed_pressure_bar: PositiveFloat | None = None
    rpm: PositiveFloat | None = None
    percussion_pressure_bar: PositiveFloat | None = None
    rop_m_per_min: PositiveFloat | None = None  # target of const_rop
    rot_pressure_bar: PositiveFloat | None = None  # reference of rot_pressure_feed
    tuning: dict[str, NonNegativeFloat] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> ControlEntry:
        if (self.feed_force_kn is None) == (self.feed_pressure_bar is None):
            raise ValueError("give exactly one of feed_force_kn and feed_pressure_bar")
        if self.mode == "const_rop" and self.rop_m_per_min is None:
            raise ValueError("mode 'const_rop' needs rop_m_per_min")
        if self.mode == "rot_pressure_feed" and self.rot_pressure_bar is None:
            raise ValueError("mode 'rot_pressure_feed' needs rot_pressure_bar")
        return self


class SiteLimits(_Model):
    """Limits allowed on site. They can only narrow the equipment limits."""

    feed_force_max_kn: PositiveFloat | None = None
    rpm_max: PositiveFloat | None = None
    torque_max_nm: PositiveFloat | None = None
    feed_speed_max_m_per_min: PositiveFloat | None = None
    percussion_pressure_max_bar: PositiveFloat | None = None


class StringEntry(_Model):
    """Rod or pipe lengths. ``rod_length_m`` None = single pass, no connections."""

    first_rod_length_m: PositiveFloat | None = None  # None = same as rod_length_m
    rod_length_m: PositiveFloat | None = None


class FeedValues(_Model):
    area_a_m2: PositiveFloat | None = None
    area_b_m2: NonNegativeFloat | None = None
    ratio: PositiveFloat | None = None
    efficiency: Annotated[float, Field(gt=0, le=1)] | None = None
    loss_kn: NonNegativeFloat | None = None
    return_pressure_bar: NonNegativeFloat | None = None
    includes_weight: bool | None = None  # the force reading already contains the string weight
    speed_max_m_per_min: PositiveFloat | None = None
    # Time-domain engine only (eqs. A6, H6).
    moving_mass_kg: PositiveFloat | None = None  # mass that moves with the feed
    tau_s: NonNegativeFloat | None = None  # first-order lag of the feed supply pressure
    approach_speed_m_per_min: PositiveFloat | None = None
    retract_speed_m_per_min: PositiveFloat | None = None


class RotationValues(_Model):
    disp_m3_per_rev: PositiveFloat | None = None
    ratio: PositiveFloat | None = None
    eff_mech: Annotated[float, Field(gt=0, le=1)] | None = None
    eff_gear: Annotated[float, Field(gt=0, le=1)] | None = None
    return_pressure_bar: NonNegativeFloat | None = None
    # Time-domain engine only (eq. H7).
    inertia_kgm2: PositiveFloat | None = None  # J_eq at the head
    eff_vol: Annotated[float, Field(gt=0, lt=1)] | None = None  # volumetric efficiency
    idle_torque_nm: NonNegativeFloat | None = None
    damping_nms: NonNegativeFloat | None = None


class StringValues(_Model):
    rod_mass_kg_per_m: NonNegativeFloat | None = None
    bit_mass_kg: NonNegativeFloat | None = None
    hammer_mass_kg: NonNegativeFloat | None = None
    pipe_od_mm: PositiveFloat | None = None
    attenuation_per_m: NonNegativeFloat | None = None
    joint_efficiency: Annotated[float, Field(gt=0, le=1)] | None = None
    drag_kn: NonNegativeFloat | None = None
    wall_torque_nm_per_m: NonNegativeFloat | None = None  # time-domain engine only (eq. H7)


class ImpactValues(_Model):
    energy_rated_j: PositiveFloat | None = None
    freq_rated_hz: PositiveFloat | None = None
    pressure_rated_bar: PositiveFloat | None = None
    contact_eta_max: Annotated[float, Field(gt=0, le=1)] | None = None
    contact_force_ref_kn: NonNegativeFloat | None = None


class WearValues(_Model):
    k_w: NonNegativeFloat | None = None
    e_ref_mj: PositiveFloat | None = None
    k_eta: NonNegativeFloat | None = None


class ContactValues(_Model):
    """Contact between bit and hole bottom (eqs. A5, A6; time-domain engine only)."""

    stiffness_kn_per_mm: PositiveFloat | None = None
    damping_ratio: NonNegativeFloat | None = None


class AirValues(_Model):
    """Compressed air of a DTH hammer or of rotary flushing (eqs. D1 to D9). Time-domain
    engine only."""

    compressor_flow_m3_per_min: PositiveFloat | None = None  # the profile value if published
    line_loss_bar: NonNegativeFloat | None = None  # receiver to hammer inlet (eq. D1)
    leak_m3_per_min: NonNegativeFloat | None = None
    bypass_m3_per_min: NonNegativeFloat | None = None  # flushing air past the hammer
    # DTH hammers without a consumption table: flow at the rated pressure, taken as
    # proportional to the inlet pressure.
    hammer_flow_m3_per_min: PositiveFloat | None = None
    nozzle_loss_bar: NonNegativeFloat | None = None  # rotary bit, at the compressor flow (eq. D9)


class WaterValues(_Model):
    """Flushing water of a top hammer. Time-domain engine only."""

    flow_l_per_min: NonNegativeFloat | None = None  # set flow
    pressure_bar: NonNegativeFloat | None = None  # pressure at the set flow (Δp = k_w·Q²)


class CuttingsValues(_Model):
    """Cuttings and their clearing (eqs. C1 to C3, C7, C8). Time-domain engine only."""

    tau_clear_s: PositiveFloat | None = None
    m_ref_kg: PositiveFloat | None = None
    capacity_kg_per_s: NonNegativeFloat | None = None  # at the nominal return velocity
    torque_debris_nm: NonNegativeFloat | None = None  # with m_ref_kg left in the hole


class MechanismValues(_Model):
    """Values that specification sheets do not publish (docs/EQUIPMENT.md §4).

    Under ``assumed`` they replace the per-method defaults and stay marked as
    assumptions; under ``actual`` they make the real mechanism differ from the nominal
    one that the site knows.
    """

    feed: FeedValues = FeedValues()
    rotation: RotationValues = RotationValues()
    string: StringValues = StringValues()
    impact: ImpactValues = ImpactValues()
    wear: WearValues = WearValues()
    contact: ContactValues = ContactValues()
    air: AirValues = AirValues()
    water: WaterValues = WaterValues()
    cuttings: CuttingsValues = CuttingsValues()


# Values under ``assumed`` and ``actual`` that only the time-domain engine uses, by group.
TIME_DOMAIN_VALUES: dict[str, frozenset[str]] = {
    "feed": frozenset(
        {"moving_mass_kg", "tau_s", "approach_speed_m_per_min", "retract_speed_m_per_min"}
    ),
    "contact": frozenset({"stiffness_kn_per_mm", "damping_ratio"}),
    "rotation": frozenset({"inertia_kgm2", "eff_vol", "idle_torque_nm", "damping_nms"}),
    "string": frozenset({"wall_torque_nm_per_m"}),
    "air": frozenset(AirValues.model_fields),
    "water": frozenset(WaterValues.model_fields),
    "cuttings": frozenset(CuttingsValues.model_fields),
}


class SensorsEntry(_Model):
    gain: dict[str, PositiveFloat] = {}  # actual gain by channel name
    calib_wob: bool = True
    calib_torque: bool = True
    # Time-domain engine only (docs/PHYSICS.md §11.4): the channels that the logger
    # records and the sensor chain by channel name, in the stored unit of the channel.
    # ``range`` is what the site knows (log/); the other values are actual (truth/).
    installed: list[str] | None = None  # None = every channel that the method makes
    offset: dict[str, float] = {}
    tau_s: dict[str, NonNegativeFloat] = {}
    delay_s: dict[str, NonNegativeFloat] = {}
    noise_cv: dict[str, NonNegativeFloat] = {}  # replaces effects.sensor_noise.noise_cv
    range: dict[str, tuple[float, float]] = {}

    @model_validator(mode="after")
    def _check(self) -> SensorsEntry:
        for name, (low, high) in self.range.items():
            if high <= low:
                raise ValueError(f"range.{name}: the upper end must be above the lower end")
        return self


SENSOR_CHAIN_FIELDS = ("installed", "offset", "tau_s", "delay_s", "noise_cv", "range")


class LoggerEntry(_Model):
    log_mode: Literal["depth", "time+depth"] = "depth"
    depth_interval_m: PositiveFloat | None = None  # None = logging.depth_interval_m
    time_rate_hz: PositiveFloat | None = None  # None = logging.time_rate_hz
    exports_state: bool = True


class SimpleV0Rotary(_Model):
    """Coefficients of eqs. R1, R2, R4 (docs/v0/PHYSICS.md §3)."""

    pr_scale: PositiveFloat = 1.0
    torque_c1: NonNegativeFloat = 0.04
    torque_c2: NonNegativeFloat = 1.0
    air_pressure0_bar: NonNegativeFloat = 3.0
    air_k_bar_per_m_per_min: NonNegativeFloat = 0.5


class SimpleV0Percussive(_Model):
    """Coefficients of eqs. P1 to P5 (docs/v0/PHYSICS.md §4)."""

    blow_energy_ref_j: PositiveFloat = 300.0
    blow_freq_ref_hz: PositiveFloat = 60.0
    pressure_ref_bar: PositiveFloat = 200.0
    efficiency0: Annotated[float, Field(gt=0, le=1)] = 0.70
    joint_loss: Annotated[float, Field(ge=0, lt=1)] = 0.04
    feed_ratio_opt: PositiveFloat = 0.40
    feed_match_width: PositiveFloat = 0.35
    k_se: PositiveFloat = 1.6
    rotation_p0_bar: NonNegativeFloat = 30.0
    rotation_c_feed: NonNegativeFloat = 0.25
    rotation_c_pr_bar: NonNegativeFloat = 8.0
    rotation_c_fracture_bar: NonNegativeFloat = 25.0
    damping_p0_bar: NonNegativeFloat = 20.0
    damping_d_feed: NonNegativeFloat = 0.5
    damping_d_pr_bar: NonNegativeFloat = 6.0
    pr_ref_m_per_min: PositiveFloat = 2.0


class EquipmentEntry(_Model):
    """One equipment configuration (``config_id``) of a scenario."""

    config_id: str
    rig_id: str | None = None  # None = config_id
    boom_id: str | None = None
    operator_id: str = "OP1"
    profile: str | None = None  # row of data/equipment.csv; None = no published limits
    method: Method
    motor: str | None = None  # option bundle of data/motor_options.csv
    tool: ToolEntry
    control: ControlEntry
    limits: SiteLimits = SiteLimits()
    string: StringEntry = StringEntry()
    assumed: MechanismValues = MechanismValues()
    actual: MechanismValues = MechanismValues()
    sensors: SensorsEntry = SensorsEntry()
    logger: LoggerEntry = LoggerEntry()
    simple_v0: SimpleV0Rotary | SimpleV0Percussive | None = None

    @field_validator("simple_v0", mode="before")
    @classmethod
    def _simple_v0_by_method(cls, value: Any, info: ValidationInfo) -> Any:
        """Validate the coefficient block against the model of the entry's method."""
        if value is None or isinstance(value, SimpleV0Rotary | SimpleV0Percussive):
            return value
        model = SimpleV0Rotary if info.data.get("method") == "ROTARY" else SimpleV0Percussive
        return model.model_validate(value)

    @model_validator(mode="after")
    def _check(self) -> EquipmentEntry:
        control = self.control
        if self.method == "ROTARY":
            if control.percussion_pressure_bar is not None:
                raise ValueError("control.percussion_pressure_bar does not apply to ROTARY")
            if control.rpm is None:
                raise ValueError("control.rpm is required for ROTARY")
            if isinstance(self.simple_v0, SimpleV0Percussive):
                raise ValueError("simple_v0 holds percussive coefficients for a ROTARY entry")
        else:
            if control.percussion_pressure_bar is None:
                raise ValueError(f"control.percussion_pressure_bar is required for {self.method}")
            if isinstance(self.simple_v0, SimpleV0Rotary):
                raise ValueError(f"simple_v0 holds rotary coefficients for a {self.method} entry")
        return self

    @property
    def kind(self) -> Literal["rotary", "percussive"]:
        return "rotary" if self.method == "ROTARY" else "percussive"


# ------------------------------------------------------------------- run-level settings


class Seeds(_Model):
    """Random seeds. ``operation`` and ``sensor`` default to ``geology``, which gives
    the random streams of a single-seed (schema 1) run."""

    geology: NonNegativeInt = 0
    operation: NonNegativeInt | None = None
    sensor: NonNegativeInt | None = None

    @model_validator(mode="before")
    @classmethod
    def _fill(cls, data: Any) -> Any:
        if isinstance(data, int) and not isinstance(data, bool):
            data = {"geology": data}
        if isinstance(data, dict):
            data = dict(data)
            geology = data.get("geology", 0)
            for name in ("operation", "sensor"):
                if data.get(name) is None:
                    data[name] = geology
        return data

    @classmethod
    def single(cls, seed: int) -> Seeds:
        return cls(geology=seed, operation=seed, sensor=seed)


class EngineConfig(_Model):
    """Engine and its steps. ``dz_m`` is the depth step of the quasi-static engine and
    the spacing of the rock samples along a hole in both engines; ``dt_s``,
    ``control_dt_s`` and ``max_hole_time_s`` belong to the time-domain engine
    (docs/PHYSICS.md §11.2)."""

    kind: Literal["quasi_static", "time_domain"] = "quasi_static"
    dz_m: PositiveFloat = 0.01
    move_time_s: NonNegativeFloat = 60.0  # between the end of a hole and the next start
    dt_s: PositiveFloat = 0.005  # internal step of the time-domain engine
    control_dt_s: PositiveFloat = 0.02  # controller period, a multiple of dt_s
    max_hole_time_s: PositiveFloat = 7200.0  # a hole that takes longer ends as "stopped"

    @model_validator(mode="after")
    def _check(self) -> EngineConfig:
        ratio = self.control_dt_s / self.dt_s
        if ratio < 1 - _RATIO_TOL or abs(ratio - round(ratio)) > _RATIO_TOL * ratio:
            raise ValueError(
                f"control_dt_s ({self.control_dt_s} s) must be a whole multiple of dt_s "
                f"({self.dt_s} s)"
            )
        return self

    @property
    def time_domain(self) -> bool:
        return self.kind == "time_domain"


class RotaryKitConfig(_Model):
    """Coefficients of eq. M1 (docs/PHYSICS.md §9.1)."""

    d0_m: PositiveFloat = 0.020
    a: PositiveFloat = 1.0
    b: NonNegativeFloat = 0.5
    mu_roll: NonNegativeFloat = 0.04


class PercussiveKitConfig(_Model):
    """Coefficients of eqs. M2 and M3 (docs/PHYSICS.md §9.2)."""

    g_index: bool = True  # rotary indexing factor; off = 1
    s_opt_frac: PositiveFloat = 0.10  # optimum gauge travel per blow, as a fraction of D
    sigma_s_frac: PositiveFloat = 0.07
    mu_perc: NonNegativeFloat = 0.5


class RockMapConfig(_Model):
    """Constants of the default rock-to-coefficient mapping (docs/PHYSICS.md §9.3)."""

    kappa_f: NonNegativeFloat = 0.005
    kappa_r: PositiveFloat = 0.05
    kappa_c: PositiveFloat = 1.08
    kappa_s: PositiveFloat = 2.0
    kappa_e: NonNegativeFloat = 0.001


class InteractionConfig(_Model):
    model: Literal["kit_v1", "simple_v0"] = "kit_v1"
    rotary: RotaryKitConfig = RotaryKitConfig()
    percussive: PercussiveKitConfig = PercussiveKitConfig()
    rock_map: RockMapConfig = RockMapConfig()


class LoggingConfig(_Model):
    depth_interval_m: PositiveFloat = 0.05
    time_rate_hz: PositiveFloat = 10.0  # samples of the time log per second (time domain)


class LoggingConfigV1(_Model):
    interval_m: PositiveFloat | None = None  # None = default per rig kind
    move_time_s: NonNegativeFloat = 60.0


class SimulationConfig(_Model):
    dz_sim_m: PositiveFloat = 0.02


class LabelSpec(_Model):
    """Synthetic independent test values drawn from the rock field (label.csv)."""

    method: Literal["ucs_lab", "point_load"] = "ucs_lab"
    hole_every: Annotated[int, Field(ge=1)] = 1  # every n-th hole in pattern order
    spacing_m: PositiveFloat = 2.0  # one specimen per this length of hole
    specimen_length_m: PositiveFloat = 0.15
    error_cv: NonNegativeFloat = 0.10
    no_recovery_fracture_index: UnitFraction = 1.0  # no specimen above this fracture index


class OutputConfig(_Model):
    plots: bool = True
    max_hole_logs: Annotated[int, Field(ge=0)] = 6


# ------------------------------------------------------------------------ scenario


class ScenarioV1(_Model):
    """Schema 1 (docs/v0/ARCHITECTURE.md §5). Read only; converted to schema 2."""

    schema_version: Literal[1] = 1
    name: str
    seed: NonNegativeInt = 0
    geology: GeologyConfig
    rigs: Annotated[list[RigConfigV1], Field(min_length=1)]
    pattern: PatternConfigV1
    effects: EffectsConfigV1 = EffectsConfigV1()
    simulation: SimulationConfig = SimulationConfig()
    logging: LoggingConfigV1 = LoggingConfigV1()
    output: OutputConfig = OutputConfig()

    @model_validator(mode="after")
    def _check(self) -> ScenarioV1:
        ids = [rig.id for rig in self.rigs]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"rigs: duplicate ids {duplicates}")
        return self


def _v1_rig_to_entry(rig: RotaryRigConfig | PercussiveRigConfig, interval_m: float | None) -> dict:
    """Equipment entry (schema 2) for a schema 1 rig: no profile, ``simple_v0`` coefficients."""
    gain = {V1_CHANNEL_MAP[name]: value for name, value in rig.sensor_gain.items()}
    entry: dict[str, Any] = {
        "config_id": rig.id,
        "rig_id": rig.id,
        "operator_id": rig.operator_id,
        "tool": {"bit_d_mm": rig.bit_diameter_mm},
        "limits": {"feed_speed_max_m_per_min": rig.limits.max_feed_speed_m_per_min},
        "logger": {"depth_interval_m": interval_m or DEFAULT_INTERVAL_M[rig.kind]},
    }
    if isinstance(rig, RotaryRigConfig):
        entry |= {
            "method": "ROTARY",
            "control": {"feed_force_kn": rig.setpoints.feed_force_kn, "rpm": rig.setpoints.rpm},
            "string": {"rod_length_m": rig.rod_length_m},
            # The schema 1 feed force is the force on the bit.
            "assumed": {"feed": {"includes_weight": True}},
            "sensors": {"gain": gain},
            "simple_v0": rig.model_dump(include=set(SimpleV0Rotary.model_fields)),
        }
        entry["limits"]["torque_max_nm"] = rig.limits.torque_max_nm
    else:
        top = rig.hammer == "top"
        entry |= {
            "method": "TH" if top else "DTH",
            "control": {
                "percussion_pressure_bar": rig.setpoints.percussion_pressure_bar,
                "feed_pressure_bar": rig.setpoints.feed_pressure_bar,
            },
            # Schema 1 applies rod changes and joint losses to top-hammer strings only.
            "string": {"rod_length_m": rig.rod_length_m if top else None},
            "sensors": {"gain": gain, "calib_wob": False, "calib_torque": False},
            "simple_v0": rig.model_dump(include=set(SimpleV0Percussive.model_fields)),
        }
    return entry


def convert_v1(data: dict[str, Any]) -> dict[str, Any]:
    """Schema 2 mapping for a schema 1 mapping (docs/PHASE2.md T1).

    The input is validated with the schema 1 models first, so errors name schema 1
    fields. A single seed feeds all three seeds, which keeps the random streams of
    Phase 1.
    """
    v1 = ScenarioV1.model_validate(data)
    pattern = v1.pattern.model_dump(mode="json", exclude={"dip_deg", "azimuth_deg"})
    pattern["theta_deg"] = theta_from_dip(v1.pattern.dip_deg)
    pattern["az_deg"] = wrap_azimuth(v1.pattern.azimuth_deg)
    return {
        "schema_version": SCHEMA_VERSION,
        "name": v1.name,
        "seeds": {"geology": v1.seed, "operation": v1.seed, "sensor": v1.seed},
        "geology": v1.geology.model_dump(mode="json", by_alias=True),
        "equipment": [_v1_rig_to_entry(rig, v1.logging.interval_m) for rig in v1.rigs],
        "pattern": pattern,
        "engine": {
            "kind": "quasi_static",
            "dz_m": v1.simulation.dz_sim_m,
            "move_time_s": v1.logging.move_time_s,
        },
        "interaction": {"model": "simple_v0"},
        "effects": v1.effects.model_dump(mode="json"),
        "output": v1.output.model_dump(mode="json"),
    }


class Scenario(_Model):
    """Schema 2 (docs/ARCHITECTURE.md §9)."""

    schema_version: Literal[2] = SCHEMA_VERSION
    name: str
    seeds: Seeds = Seeds()
    geology: GeologyConfig
    equipment: Annotated[list[EquipmentEntry], Field(min_length=1)]
    pattern: PatternConfig
    engine: EngineConfig = EngineConfig()
    interaction: InteractionConfig = InteractionConfig()
    effects: EffectsConfig = EffectsConfig()
    operation: OperationConfig = OperationConfig()
    survey: SurveyConfig = SurveyConfig()
    logging: LoggingConfig = LoggingConfig()
    labels: list[LabelSpec] = []
    output: OutputConfig = OutputConfig()

    @model_validator(mode="before")
    @classmethod
    def _upgrade(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        version = data.get("schema_version", 1 if "rigs" in data else SCHEMA_VERSION)
        if version == 1:
            return convert_v1(data)
        if "seed" in data:  # shorthand for one seed for everything
            data = dict(data)
            seed = data.pop("seed")
            if "seeds" in data:
                raise ValueError("give either seed or seeds, not both")
            data["seeds"] = seed
        return data

    @model_validator(mode="after")
    def _check(self) -> Scenario:
        ids = [entry.config_id for entry in self.equipment]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"equipment: duplicate config_id {duplicates}")
        dz = self.engine.dz_m
        self._check_engine()
        for i, entry in enumerate(self.equipment):
            interval = self.interval_for(entry)
            ratio = interval / dz
            if ratio < 1 - _RATIO_TOL or abs(ratio - round(ratio)) > _RATIO_TOL * ratio:
                raise ValueError(
                    f"equipment[{i}] ({entry.config_id}): the depth interval ({interval} m) "
                    f"must be a whole multiple of engine.dz_m ({dz} m)"
                )
            if self.interaction.model == "simple_v0":
                if entry.kind == "percussive" and entry.control.feed_pressure_bar is None:
                    raise ValueError(
                        f"equipment[{i}] ({entry.config_id}): simple_v0 percussive models "
                        "need control.feed_pressure_bar"
                    )
            elif entry.control.rpm is None:
                raise ValueError(
                    f"equipment[{i}] ({entry.config_id}): control.rpm is required for kit_v1"
                )
            self._check_equipment(i, entry)
        if isinstance(self.pattern, HoleListPattern):
            for j, hole in enumerate(self.pattern.holes):
                if hole.config_id is not None and hole.config_id not in ids:
                    raise ValueError(
                        f"pattern.holes[{j}].config_id '{hole.config_id}' is not an equipment "
                        f"config_id {ids}"
                    )
        for j, injection in enumerate(self.effects.injections):
            if injection.config_id is not None and injection.config_id not in ids:
                raise ValueError(
                    f"effects.injections[{j}].config_id '{injection.config_id}' is not an "
                    f"equipment config_id {ids}"
                )
        for j, action in enumerate(self.operation.actions):
            if action.config_id is not None and action.config_id not in ids:
                raise ValueError(
                    f"operation.actions[{j}].config_id '{action.config_id}' is not an "
                    f"equipment config_id {ids}"
                )
        return self

    def _check_engine(self) -> None:
        """What each engine supports (docs/PHASE3.md, design 1)."""
        if self.engine.time_domain:
            if self.interaction.model != "kit_v1":
                raise ValueError(
                    f"engine.kind 'time_domain' supports interaction.model 'kit_v1' only, "
                    f"got interaction.model '{self.interaction.model}' (Phase 3 design, "
                    "docs/PHASE3.md)"
                )
            for i, entry in enumerate(self.equipment):
                rate = self.rate_for(entry)
                assert rate is not None
                steps = 1.0 / (rate * self.engine.dt_s)
                if steps < 1 - _RATIO_TOL or abs(steps - round(steps)) > _RATIO_TOL * steps:
                    raise ValueError(
                        f"equipment[{i}] ({entry.config_id}): the sample period of the time "
                        f"log (1 / time_rate_hz = {1.0 / rate:g} s) must be a whole multiple "
                        f"of engine.dt_s ({self.engine.dt_s} s)"
                    )
            return
        for where in self._time_domain_only():
            raise ValueError(
                f"{where} only has a meaning in the time-domain engine; engine.kind is "
                "'quasi_static' (docs/PHASE3.md, design 1)"
            )

    def _time_domain_only(self) -> list[str]:
        """Settings given in this scenario that only the time-domain engine uses."""
        found: list[str] = []
        for i, entry in enumerate(self.equipment):
            for side in ("assumed", "actual"):
                given = getattr(entry, side).model_dump(exclude_none=True)
                for group, names in TIME_DOMAIN_VALUES.items():
                    for name in sorted(names & set(given.get(group, {}))):
                        found.append(f"equipment[{i}].{side}.{group}.{name}")
            for name in SENSOR_CHAIN_FIELDS:
                if getattr(entry.sensors, name):
                    found.append(f"equipment[{i}].sensors.{name}")
            if entry.control.mode != "const_feed_force":
                found.append(f"equipment[{i}].control.mode")
            for name in CONTROL_TIME_FIELDS:
                if getattr(entry.control, name):
                    found.append(f"equipment[{i}].control.{name}")
        for i, injection in enumerate(self.effects.injections):
            if injection.type not in QUASI_STATIC_INJECTIONS:
                found.append(f"effects.injections[{i}] (type {injection.type})")
        for i, action in enumerate(self.operation.actions):
            found.append(f"operation.actions[{i}] (type {action.type})")
        for i, command in enumerate(self.operation.commands):
            found.append(f"operation.commands[{i}] (type {command.type})")
        for i, feature in enumerate(self.geology.features):
            if feature.type in ANALYTIC_FEATURES:
                found.append(f"geology.features[{i}] (type {feature.type})")
        return found

    def _check_equipment(self, index: int, entry: EquipmentEntry) -> None:
        """Limit region of one entry (docs/EQUIPMENT.md §3, §4)."""
        from mwd_sim.equipment.rig_config import resolve_rig_config

        try:
            resolve_rig_config(
                entry, self.interaction.model, self.interval_for(entry), self.rate_for(entry)
            )
        except ValueError as error:
            raise ValueError(f"equipment[{index}] ({entry.config_id}): {error}") from error

    def rig_configs(self) -> list[RigConfig]:
        """Resolved equipment configurations, in scenario order."""
        from mwd_sim.equipment.rig_config import resolve_rig_config

        return [
            resolve_rig_config(
                entry, self.interaction.model, self.interval_for(entry), self.rate_for(entry)
            )
            for entry in self.equipment
        ]

    @property
    def seed(self) -> int:
        """The geology seed; equals every seed when only one was given."""
        return self.seeds.geology

    @property
    def config_ids(self) -> list[str]:
        return [entry.config_id for entry in self.equipment]

    def interval_for(self, entry: EquipmentEntry) -> float:
        """Depth interval of the log of one equipment configuration."""
        own = entry.logger.depth_interval_m
        return own if own is not None else self.logging.depth_interval_m

    def rate_for(self, entry: EquipmentEntry) -> float | None:
        """Sample rate of the time log of one configuration; None in the quasi-static
        engine, which has no time samples."""
        if not self.engine.time_domain:
            return None
        own = entry.logger.time_rate_hz
        return own if own is not None else self.logging.time_rate_hz

    def samples_per_record(self, entry: EquipmentEntry) -> int:
        return round(self.interval_for(entry) / self.engine.dz_m)

    def with_seed(self, seed: int) -> Scenario:
        """Copy with every seed replaced by ``seed``."""
        return self.model_copy(update={"seeds": Seeds.single(seed)})

    def to_dict(self) -> dict[str, Any]:
        """Plain dict with defaults filled in, suitable for YAML/JSON output."""
        return self.model_dump(mode="json", by_alias=True)


def load_scenario(path: str | Path) -> Scenario:
    """Read and validate a scenario YAML file (schema 2, or schema 1 converted)."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: scenario file must contain a YAML mapping at the top level")
    return Scenario.model_validate(data)
