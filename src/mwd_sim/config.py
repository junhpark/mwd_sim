"""Scenario schema (pydantic v2) and YAML loader.

The top-level keys follow docs/v0/ARCHITECTURE.md §5. Coefficient defaults follow
docs/v0/PHYSICS.md. Field names carry unit suffixes; values are converted to SI
inside the engine, not here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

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
DEFAULT_INTERVAL_M = {"rotary": 0.1, "percussive": 0.02}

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


class UnitConfig(_Model):
    rock_class: Literal["soft", "medium", "hard"] = Field(alias="class")
    ucs_mean_mpa: PositiveFloat
    ucs_cv: NonNegativeFloat = 0.2
    abrasivity: UnitFraction = 0.4
    fracture_index: UnitFraction = 0.0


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


FeatureConfig = Annotated[FractureZoneConfig | VoidConfig, Field(discriminator="type")]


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


# ------------------------------------------------------------------------------ rigs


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


RigConfig = Annotated[RotaryRigConfig | PercussiveRigConfig, Field(discriminator="kind")]


# --------------------------------------------------------------------------- pattern

Assignment = Literal["round_robin", "by_row", "by_block"]


class BenchGridPattern(_Model):
    type: Literal["bench_grid"]
    first_collar_m: Vec3
    rows: Annotated[int, Field(ge=1)]  # along y
    cols: Annotated[int, Field(ge=1)]  # along x
    burden_m: PositiveFloat  # row spacing (y)
    spacing_m: PositiveFloat  # hole spacing within a row (x)
    staggered: bool = False
    hole_length_m: PositiveFloat
    dip_deg: Annotated[float, Field(gt=0, le=90)] = 90.0  # below horizontal, 90 = vertical
    azimuth_deg: float = 0.0
    assignment: Assignment = "round_robin"


class FaceParallelPattern(_Model):
    type: Literal["face_parallel"]
    face_origin_m: Vec3
    width_m: NonNegativeFloat
    height_m: NonNegativeFloat
    n_horizontal: Annotated[int, Field(ge=1)]
    n_vertical: Annotated[int, Field(ge=1)]
    hole_length_m: PositiveFloat
    dip_deg: Annotated[float, Field(gt=-90, lt=90)] = 0.0  # below horizontal
    azimuth_deg: float = 0.0
    assignment: Assignment = "round_robin"


PatternConfig = Annotated[BenchGridPattern | FaceParallelPattern, Field(discriminator="type")]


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
    """Eq. E1 (docs/v0/PHYSICS.md §5.2)."""

    enabled: bool = True
    w_max: Annotated[float, Field(ge=0, lt=1)] = 0.35
    wear_length_m: PositiveFloat = 300.0  # L_w
    bit_life_m: PositiveFloat = 1500.0
    bit_life_spread: Annotated[float, Field(ge=0, lt=1)] = 0.2


class LimitsEffectConfig(_Model):
    enabled: bool = True


class RodChangeConfig(_Model):
    enabled: bool = True
    n_samples: Annotated[int, Field(ge=1)] = 3
    time_s: NonNegativeFloat = 60.0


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


class EffectsConfig(_Model):
    control_variation: ControlVariationConfig = ControlVariationConfig()
    collar: CollarConfig = CollarConfig()
    fracture: FractureEffectConfig = FractureEffectConfig()
    void: VoidEffectConfig = VoidEffectConfig()
    bit_wear: BitWearConfig = BitWearConfig()
    limits: LimitsEffectConfig = LimitsEffectConfig()
    rod_change: RodChangeConfig = RodChangeConfig()
    sensor_noise: SensorNoiseConfig = SensorNoiseConfig()

    @classmethod
    def all_disabled(cls) -> EffectsConfig:
        """Effects config with every effect switched off."""
        return cls(**{name: {"enabled": False} for name in cls.model_fields})


# ------------------------------------------------------------------- run-level settings


class SimulationConfig(_Model):
    dz_sim_m: PositiveFloat = 0.02


class LoggingConfig(_Model):
    interval_m: PositiveFloat | None = None  # None = default per rig kind
    move_time_s: NonNegativeFloat = 60.0

    def interval_for(self, kind: str) -> float:
        return self.interval_m if self.interval_m is not None else DEFAULT_INTERVAL_M[kind]


class OutputConfig(_Model):
    plots: bool = True
    max_hole_logs: Annotated[int, Field(ge=0)] = 6


class Scenario(_Model):
    name: str
    seed: Annotated[int, Field(ge=0)] = 0
    geology: GeologyConfig
    rigs: Annotated[list[RigConfig], Field(min_length=1)]
    pattern: PatternConfig
    effects: EffectsConfig = EffectsConfig()
    simulation: SimulationConfig = SimulationConfig()
    logging: LoggingConfig = LoggingConfig()
    output: OutputConfig = OutputConfig()

    @model_validator(mode="after")
    def _check(self) -> Scenario:
        ids = [rig.id for rig in self.rigs]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"rigs: duplicate ids {duplicates}")
        dz = self.simulation.dz_sim_m
        for kind in sorted({rig.kind for rig in self.rigs}):
            interval = self.logging.interval_for(kind)
            ratio = interval / dz
            if ratio < 1 - _RATIO_TOL or abs(ratio - round(ratio)) > _RATIO_TOL * ratio:
                raise ValueError(
                    f"logging.interval_m ({interval} m for {kind} rigs) must be a whole "
                    f"multiple of simulation.dz_sim_m ({dz} m)"
                )
        return self

    def samples_per_record(self, kind: str) -> int:
        return round(self.logging.interval_for(kind) / self.simulation.dz_sim_m)

    def to_dict(self) -> dict[str, Any]:
        """Plain dict with defaults filled in, suitable for YAML/JSON output."""
        return self.model_dump(mode="json", by_alias=True)


def load_scenario(path: str | Path) -> Scenario:
    """Read and validate a scenario YAML file."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: scenario file must contain a YAML mapping at the top level")
    return Scenario.model_validate(data)
