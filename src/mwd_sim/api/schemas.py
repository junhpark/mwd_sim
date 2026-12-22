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


ERRORS: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorBody},
    404: {"model": ErrorBody},
    422: {"model": ErrorBody},
}
