"""Response models of the API (docs/PHASE4.md, design 3). The web UI gets its types
from the OpenAPI document that these models make.

Tables come column-wise: ``{"columns": {"md_m": [...], "rop_m_s": [...]}}``, values in
stored (SI) units, blanks as null.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

Cell = float | int | str | bool | None
Columns = dict[str, list[Cell]]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FieldError(_Model):
    loc: str
    msg: str
    type: str | None = None


class ErrorDetail(_Model):
    code: str
    message: str
    errors: list[FieldError] = []


class ErrorBody(_Model):
    detail: ErrorDetail


# -------------------------------------------------------------------------- meta


class Channel(_Model):
    name: str
    unit: str
    kind: str
    meaning: str
    display_unit: str
    factor: float
    offset: float


class QualityBit(_Model):
    bit: int
    name: str
    meaning: str
    set_by: str


class State(_Model):
    name: str
    meaning: str
    new_depth: bool


class Track(_Model):
    channel: str
    label: str
    command: str | None = None
    truth: str | None = None


class Colors(_Model):
    measured: str
    truth: str
    command: str
    bottom: str
    ink: str
    ink_secondary: str
    grid: str
    axis: str
    surface: str
    void: str
    sequential: list[str]
    categorical: list[str]
    state_drill: str
    state_new_depth: str
    state_other: str


class Tracks(_Model):
    depth: list[Track]
    time: list[Track]
    colors: Colors
    new_depth_states: list[str]


class Meta(_Model):
    package: str
    version: str
    contract_version: str
    channels: list[Channel]
    quality_bits: list[QualityBit]
    states: list[State]
    event_types: list[str]
    truth_event_types: list[str]
    tracks: Tracks


# -------------------------------------------------------------------------- runs


class RunInfo(_Model):
    run_id: str
    name: str
    kind: str
    engine: str | None = None
    holes: int | None = None
    has_truth: bool
    has_time_log: bool
    created_utc: str | None = None
    read_only: bool


class RunList(_Model):
    runs: list[RunInfo]


class TableNames(_Model):
    log: list[str]
    truth: list[str]


class CommandRecord(_Model):
    hole_id: str
    t_s: float
    type: str
    taken: bool
    note: str = ""


class RunSummary(_Model):
    run_id: str
    read_only: bool
    name: str
    kind: str
    engine: str | None = None
    created_utc: str | None = None
    version: str | None = None
    contract_version: str | None = None
    seeds: dict[str, int] | None = None
    has_truth: bool
    has_geology: bool
    has_time_log: bool
    has_prediction: bool
    has_scenario: bool
    tables: TableNames
    channels: list[str]
    sample_channels: list[str]
    holes: Columns
    configs: Columns
    tool_runs: Columns
    commands: list[CommandRecord] = []
    prediction_targets: list[str] = []


class HoleTable(_Model):
    """A table of one hole. ``truth`` and ``has_truth`` come only with ``truth=1``."""

    hole_id: str
    rows: int | None = None
    columns: Columns
    has_truth: bool | None = None
    truth: Columns | None = None


class SampleTable(HoleTable):
    total_rows: int
    decimated: bool


class DetailValue(_Model):
    name: str
    kind: str
    unit: str
    value: float | int | None = None
    blank_reason: str | None = None
    saturated: bool | None = None


class DetailBit(_Model):
    bit: int
    name: str
    fraction: float | None = None


class DetailQuality(_Model):
    value: int
    bits: list[DetailBit]


class Calibration(_Model):
    wob: bool | None = None
    torque: bool | None = None


class IntervalDetail(_Model):
    hole_id: str
    index: int
    pass_id: int
    from_md_m: float | None = None
    to_md_m: float | None = None
    config_id: str | None = None
    run_id: str | None = None
    state_main: str | None = None
    new_length_m: float | None = None
    config: dict[str, Cell] | None = None
    calibration: Calibration
    tool_run: dict[str, Cell] | None = None
    values: list[DetailValue]
    quality: DetailQuality
    has_truth: bool | None = None
    truth: dict[str, Cell] | None = None


class DisplayUnit(_Model):
    stored: str
    unit: str
    factor: float
    offset: float


class HolePath(_Model):
    hole_id: str
    config_id: str | None = None
    collar_m: list[float] | None = None
    pass_id: list[int]
    md_m: list[float | None]
    points_m: list[list[float | None]] | None = None  # east, north, up
    values: list[float | None] | None = None


class Paths(_Model):
    channel: str | None = None
    holes: list[HolePath]
    range: list[float] | None = None
    unit: DisplayUnit | None = None


class GeologyField(_Model):
    name: str
    dtype: str
    min: float | None = None
    max: float | None = None


class Structure(_Model):
    type: str
    center_m: list[float]
    radii_m: list[float] | None = None
    normal: list[float] | None = None
    strike_deg: float | None = None
    dip_deg: float | None = None
    radius_m: float | None = None
    thickness_m: float | None = None
    unit: str | None = None
    filling: str | None = None


class Geology(_Model):
    has_truth: bool
    origin_m: list[float] | None = None
    cell_m: list[float] | None = None
    shape: list[int] | None = None
    unit_names: list[str] | None = None
    fields: list[GeologyField] | None = None
    order: str | None = None
    byte_order: str | None = None
    structures: list[Structure] | None = None


class Metric(_Model):
    key: str
    unit: str
    needs_truth: bool


class Kpi(_Model):
    metrics: list[Metric]
    has_truth: bool
    run: dict[str, Cell]
    configs: list[dict[str, Cell]]
    holes: list[dict[str, Cell]]
    notes: list[str]


# --------------------------------------------------------------------- scenarios


class Problem(_Model):
    loc: str
    msg: str


class PresetInfo(_Model):
    name: str
    source: str  # preset (an example of the package), workspace
    note: str


class PresetList(_Model):
    presets: list[PresetInfo]


class Preset(_Model):
    name: str
    yaml: str
    scenario: dict[str, Any] | None = None  # defaults filled in; None if not valid
    errors: list[Problem]


class MotorOption(_Model):
    motor: str
    torque_max_nm: float
    rpm_max: float
    source: str


class Profile(_Model):
    profile: str
    method: str
    hole_d_mm: list[float | None] | None = None
    feed_force_max_kn: float | None = None
    rpm_max: float | None = None
    torque_max_nm: float | None = None
    impact_power_kw: float | None = None
    impact_freq_hz: float | None = None
    impact_pressure_max_bar: float | None = None
    motors: list[MotorOption]
    source: str
    notes: str


class Tool(_Model):
    tool_id: str
    kind: str
    methods: list[str]
    series: str
    variant: str
    size_mm: list[float | None] | None = None
    wob_kn: list[float | None] | None = None
    rpm: list[float | None] | None = None
    source: str
    notes: str


class EquipmentCatalog(_Model):
    profiles: list[Profile]
    tools: list[Tool]
    methods: list[str]
    control_modes: list[str]
    options: dict[str, list[str]]  # choices of the other enumerated scenario fields


class SettingLimit(_Model):
    """Bounds of one scenario field, in the unit of that field."""

    field: str  # path below the equipment entry, e.g. control.rpm
    unit: str
    low: float | None = None
    high: float | None = None
    low_source: str | None = None
    high_source: str | None = None


class ConfigLimits(_Model):
    config_id: str
    method: str
    profile: str | None = None
    tool_id: str | None = None
    settings: list[SettingLimit]
    torque_max_nm: float | None = None
    torque_max_source: str | None = None
    rot_power_max_kw: float | None = None
    rot_power_max_source: str | None = None
    assumed: list[str]


class Validation(_Model):
    ok: bool
    errors: list[Problem]
    scenario: dict[str, Any] | None = None
    holes: int | None = None
    limits: list[ConfigLimits]
    yaml: str | None = None  # the scenario as text: as given, or written from the mapping
    raw: dict[str, Any] | None = None  # the scenario as read, without defaults


class GeologyPreview(Geology):
    preview_id: str
    seed: int


class Job(_Model):
    job_id: str
    kind: str
    name: str
    state: str  # queued, running, done, failed
    done: int
    total: int
    result_id: str | None = None
    run_id: str | None = None
    error: str | None = None


class JobList(_Model):
    jobs: list[Job]


class CompareVariant(_Model):
    name: str
    changes: dict[str, Any]


class CompareExample(_Model):
    name: str
    base: str  # a preset
    note: str
    variants: list[CompareVariant]


class CompareInfo(_Model):
    compare_id: str
    name: str
    created_utc: str | None = None
    variants: list[str]


class CompareList(_Model):
    comparisons: list[CompareInfo]
    examples: list[CompareExample]


class CompareRow(_Model):
    name: str
    changes: dict[str, Any]
    run_id: str
    missing: bool  # the run has been removed
    methods: list[str] | None = None
    kpi: dict[str, Cell] | None = None


class Comparison(_Model):
    compare_id: str
    name: str
    created_utc: str | None = None
    has_truth: bool
    yaml: str  # the base scenario
    metrics: list[Metric]
    rows: list[CompareRow]
    holes: list[str]  # the holes that every run has
    notes: list[str]


class SessionInfo(_Model):
    session_id: str
    name: str
    truth: bool
    holes: int
    title: str | None = None  # of the site card that the session was made from


# ---------------------------------------------------------------- sites (Phase 5)


class CardValues(_Model):
    """What a scenario says of itself on a site card."""

    name: str
    site_kind: str  # bench, drift, fan
    rig_kind: str  # surface, jumbo, longhole
    method: str  # ROTARY, TH, DTH
    holes: int
    hole_length_m: list[float]  # shortest, longest


class SiteCard(_Model):
    id: str
    scenario: str
    title: str
    summary: str
    watch: list[str]
    speed: float
    problem: str | None = None  # why the card cannot be drilled
    values: CardValues | None = None


class WorkspaceSite(_Model):
    """A scenario of the workspace that a session can drill."""

    name: str
    note: str
    values: CardValues


class Sites(_Model):
    sites: list[SiteCard]
    scenarios: list[WorkspaceSite]


class Plane(_Model):
    point_m: list[float]
    normal: list[float]


class SiteBounds(_Model):
    origin_m: list[float]
    size_m: list[float]


class SiteGeometry(_Model):
    """A bench (``top_z_m``, ``floor_z_m``, ``face``) or an opening (``axis`` to
    ``length_m``; a drift ends at ``face``, a fan starts at ``pivot_m``)."""

    floor_z_m: float
    top_z_m: float | None = None
    face: Plane | None = None
    axis: list[float] | None = None
    across: list[float] | None = None
    centre_m: list[float] | None = None
    width_m: float | None = None
    roof_z_m: float | None = None
    length_m: float | None = None
    pivot_m: list[float] | None = None


class SiteHole(_Model):
    hole_id: str
    index: int
    collar_m: list[float]
    direction: list[float]
    length_m: float
    theta_deg: float
    az_deg: float


class Site(_Model):
    kind: str  # bench, drift, fan
    bounds: SiteBounds
    geometry: SiteGeometry
    holes: list[SiteHole]


class RigDisplay(_Model):
    """Drawing sizes; not specifications."""

    stroke_m: float  # how far the head travels on the feed
    feed_length_m: float
    body_m: list[float]
    boom_length_m: float


class Rig(_Model):
    kind: str  # surface, jumbo, longhole
    method: str
    config_id: str
    rod_length_m: float | None = None  # None: the hole is drilled in one pass
    first_rod_length_m: float | None = None
    rod_change_s: float | None = None  # None: a connection takes no time
    bit_diameter_m: float
    display: RigDisplay


class GaugeBand(_Model):
    kind: str  # low, normal, limit
    low: float
    high: float


class Gauge(_Model):
    """A gauge of the console: shown = stored * factor + offset, in ``unit``."""

    channel: str
    label: str
    unit: str
    factor: float
    offset: float
    kind: str  # measured, derived
    setting: str | None = None  # the operator's setting that it belongs to
    min: float
    max: float
    bands: list[GaugeBand]


class RunSite(_Model):
    site: Site | None = None
    rig: Rig | None = None
    gauges: list[Gauge]
    warning_states: list[str]
    warning_events: list[str]


class SessionDone(_Model):
    run_id: str


# The descriptions are given here: the default ones are the status phrases of the
# Python version, and the OpenAPI document must not depend on it.
class ImportFinding(_Model):
    """One finding of the checker (``contract/check.py``)."""

    check: str
    severity: str  # error, warning
    table: str
    count: int
    message: str
    hole_id: str | None = None


class ImportResult(_Model):
    """What an import made and what the checker says about it. ``run_id`` is null if
    the run was not kept."""

    ok: bool
    run_id: str | None = None
    table: str  # interval, sample
    rows: dict[str, int]
    findings: list[ImportFinding]


ERRORS: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorBody, "description": "Bad request"},
    403: {"model": ErrorBody, "description": "Not allowed"},
    404: {"model": ErrorBody, "description": "Not found"},
    409: {"model": ErrorBody, "description": "Conflict"},
    413: {"model": ErrorBody, "description": "Too large"},
    422: {"model": ErrorBody, "description": "Not valid"},
}
