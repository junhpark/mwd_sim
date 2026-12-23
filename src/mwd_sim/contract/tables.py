"""Table schemas of the data contract, version 1 (docs/DATA_CONTRACT.md §3, §4).

A schema lists the columns of a table with their type and unit, which of them must be
present, which may be blank, and the key. Depth and time logs also take the measured
channels of ``data/channels.csv`` as columns; only installed channels appear.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd
from pandas.api import types as pdt

from mwd_sim.measurement.channels import CHANNELS, MEASURED_ORDER, SENSOR_CHANNELS
from mwd_sim.measurement.quality import QFRAC_COLUMNS

DType = Literal["str", "int", "float", "bool"]
Side = Literal["log", "truth", "prediction"]


@dataclass(frozen=True)
class Column:
    name: str
    dtype: DType
    unit: str = ""
    required: bool = True  # the column must be present
    nullable: bool = True  # cells may be blank


@dataclass(frozen=True)
class TableSchema:
    name: str
    side: Side
    file: str
    key: tuple[str, ...]
    columns: tuple[Column, ...]
    channels: bool = False  # also takes measured channel columns
    channels_after: str = ""  # channel columns go after this column
    channels_before: str = ""  # or before this one, when the column above is optional

    @property
    def column_names(self) -> tuple[str, ...]:
        return tuple(c.name for c in self.columns)

    def column(self, name: str) -> Column | None:
        for column in self.columns:
            if column.name == name:
                return column
        if self.channels and name in SENSOR_CHANNELS:
            return Column(name, "float", CHANNELS[name].unit, required=False)
        return None


def _c(name: str, dtype: DType = "float", unit: str = "", **kwargs: bool) -> Column:
    return Column(name, dtype, unit, **kwargs)


def _key(name: str, dtype: DType = "str", unit: str = "") -> Column:
    return Column(name, dtype, unit, required=True, nullable=False)


_INTERVAL_KEY = (
    _key("hole_id"),
    _key("pass_id", "int"),
    _key("from_md_m", "float", "m"),
    _key("to_md_m", "float", "m"),
)

RIG_CONFIG = TableSchema(
    "rig_config",
    "log",
    "log/rig_config.csv",
    ("config_id",),
    (
        _key("config_id"),
        _c("rig_id", "str"),
        _c("boom_id", "str"),
        _c("profile", "str"),
        _c("method", "str", nullable=False),
        _c("head", "str"),
        _c("motor", "str"),
        _c("firmware", "str"),
        _c("sensor_cal_date", "str"),
        _c("bit_type", "str"),
        _c("bit_d_nominal_m", unit="m"),
        _c("rod_length_m", unit="m"),
        _c("rod_mass_kg_per_m", unit="kg/m"),
        _c("pipe_od_m", unit="m"),
        _c("flushing", "str"),
        _c("feed_area_A_m2", unit="m2"),
        _c("feed_area_B_m2", unit="m2"),
        _c("feed_ratio"),
        _c("feed_eff"),
        _c("rot_disp_m3_per_rev", unit="m3/rev"),
        _c("rot_ratio"),
        _c("log_mode", "str", nullable=False),
        _c("time_rate_hz", unit="Hz"),
        _c("depth_interval_m", unit="m"),
        _c("exports_state", "bool", nullable=False),
        _c("calib_wob", "bool", nullable=False),
        _c("calib_torque", "bool", nullable=False),
    ),
)

HOLE = TableSchema(
    "hole",
    "log",
    "log/hole.csv",
    ("hole_id",),
    (
        _key("hole_id"),
        _c("site", "str"),
        _c("zone", "str"),
        _c("bench_or_round", "str"),
        _c("config_id", "str", nullable=False),
        _c("order", "int"),
        _c("plan_e_m", unit="m"),
        _c("plan_n_m", unit="m"),
        _c("plan_u_m", unit="m"),
        _c("collar_e_m", unit="m"),
        _c("collar_n_m", unit="m"),
        _c("collar_u_m", unit="m"),
        _c("crs", "str"),
        _c("plan_theta_deg", unit="deg"),
        _c("plan_az_deg", unit="deg"),
        _c("plan_length_m", unit="m"),
        _c("t_start_s", unit="s"),
        _c("t_end_s", unit="s"),
        _c("end_reason", "str"),
    ),
)

SURVEY = TableSchema(
    "survey",
    "log",
    "log/survey.csv",
    ("hole_id", "version", "md_m"),
    (
        _key("hole_id"),
        _key("version"),
        _key("md_m", "float", "m"),
        _c("theta_deg", unit="deg"),
        _c("az_deg", unit="deg"),
        _c("e_m", unit="m"),
        _c("n_m", unit="m"),
        _c("u_m", unit="m"),
        _c("sigma_deg", unit="deg"),
    ),
)

TOOL_RUN = TableSchema(
    "tool_run",
    "log",
    "log/tool_run.csv",
    ("run_id",),
    (
        _key("run_id"),
        _c("config_id", "str", nullable=False),
        _c("bit_serial", "str"),
        _c("bit_type", "str"),
        _c("t_start_s", unit="s"),
        _c("t_end_s", unit="s"),
        _c("hole_first", "str"),
        _c("hole_last", "str"),
        _c("drilled_m", unit="m"),
        _c("regrind_count", "int"),
        _c("bit_d_measured_m", unit="m"),
        _c("change_reason", "str"),
    ),
)

EVENT_TYPES = (
    "collar",
    "limit",
    "anti_jam",
    "rod_change",
    "reentry",
    "ream",
    "flush_only",
    "stop",
    "fault",
    "end",
    "bit_change",
    "logger_gap",
    "clock_reset",
    "depth_jump",
    "value_frozen",
)
EVENT_SOURCES = ("controller", "logger", "operator")

EVENT = TableSchema(
    "event",
    "log",
    "log/event.csv",
    ("event_id",),
    (
        _key("event_id", "int"),
        _c("hole_id", "str", nullable=False),
        _c("pass_id", "int"),
        _c("t_start_s", unit="s"),
        _c("t_end_s", unit="s"),
        _c("md_start_m", unit="m"),
        _c("md_end_m", unit="m"),
        _c("type", "str", nullable=False),
        _c("source", "str", nullable=False),
        _c("result", "str"),
    ),
)

INTERVAL = TableSchema(
    "interval",
    "log",
    "log/interval.csv",
    ("hole_id", "pass_id", "from_md_m", "to_md_m"),
    (
        *_INTERVAL_KEY,
        _c("config_id", "str", nullable=False),
        _c("run_id", "str"),
        _c("rod_count", "int"),
        _c("e_m", unit="m"),
        _c("n_m", unit="m"),
        _c("u_m", unit="m"),
        _c("t_valid_s", unit="s"),
        _c("t_total_s", unit="s", required=False),
        _c("new_length_m", unit="m"),
        _c("rop_m_s", unit="m/s"),
        _c("wob_N", unit="N", required=False),
        _c("torque_bit_Nm", unit="Nm", required=False),
        _c("work_axial_J", unit="J", required=False),
        _c("work_rot_J", unit="J", required=False),
        _c("work_impact_J", unit="J", required=False),
        _c("work_lost_J", unit="J", required=False),
        _c("volume_new_m3", unit="m3"),
        _c("se_MPa", unit="MPa", required=False),
        _c("n_samples", "int"),
        _c("missing_frac"),
        _c("state_main", "str", required=False),
        _c("quality", "int", nullable=False),
        *(_c(name, required=False) for name in QFRAC_COLUMNS),
    ),
    channels=True,
    channels_after="new_length_m",
)

_SAMPLE_KEY = (
    _key("hole_id"),
    _key("pass_id", "int"),
    _key("t_s", "float", "s"),
    _key("seq", "int"),
)

# Time log of the time-domain engine (docs/DATA_CONTRACT.md §3.5).
SAMPLE = TableSchema(
    "sample",
    "log",
    "log/sample.csv",
    ("hole_id", "pass_id", "t_s", "seq"),
    (
        *_SAMPLE_KEY,
        _c("t_utc", "str", required=False),
        _c("md_m", unit="m"),
        _c("bottom_m", unit="m"),
        _c("rod_count", "int"),
        _c("mode", "str"),
        _c("state", "str", required=False),
        _c("feed_cmd", unit="Pa_g"),
        _c("rpm_cmd", unit="rpm"),
        _c("rop_cmd_m_s", unit="m/s", required=False),
        _c("rop_m_s", unit="m/s"),
        _c("quality", "int", nullable=False),
    ),
    channels=True,
    channels_after="rop_cmd_m_s",
    channels_before="rop_m_s",
)

LABEL_METHODS = ("ucs_lab", "point_load", "schmidt", "core_log", "televiewer")

LABEL = TableSchema(
    "label",
    "log",
    "log/label.csv",
    ("label_id",),
    (
        _key("label_id"),
        _c("hole_id", "str", nullable=False),
        _c("method", "str", nullable=False),
        _c("from_md_m", unit="m"),
        _c("to_md_m", unit="m"),
        _c("e_m", unit="m"),
        _c("n_m", unit="m"),
        _c("u_m", unit="m"),
        _c("value"),
        _c("unit", "str"),
        _c("sigma"),
        _c("orientation", "str"),
        _c("moisture", "str"),
        _c("match_basis", "str"),
    ),
)

INTERVAL_TRUTH = TableSchema(
    "interval_truth",
    "truth",
    "truth/interval_truth.csv",
    ("hole_id", "pass_id", "from_md_m", "to_md_m"),
    (
        *_INTERVAL_KEY,
        _c("unit_id", "int"),
        _c("unit_name", "str"),
        _c("ucs_MPa", unit="MPa"),
        _c("abrasivity"),
        _c("fracture_index"),
        _c("void_frac"),
        _c("f0_N", unit="N", required=False),
        _c("k_cut_MPa", unit="MPa", required=False),
        _c("s_break_MPa", unit="MPa", required=False),
        _c("e_threshold_J", unit="J", required=False),
        _c("wob_true_N", unit="N"),
        _c("torque_bit_true_Nm", unit="Nm"),
        _c("e_abs_J", unit="J", required=False),
        _c("eta_transfer", required=False),
        _c("eta_contact", required=False),
        _c("eta_clear"),
        _c("m_cut_kg", unit="kg"),
        _c("eta_wear"),
        _c("wear_w"),
        _c("dp_hammer_Pa", unit="Pa", required=False),
        _c("u_return_m_s", unit="m/s", required=False),
        _c("rock_length_m", unit="m", required=False),
        _c("rop_true_m_s", unit="m/s"),
        _c("se_true_MPa", unit="MPa"),
        _c("state_true", "str"),
    ),
)

EVENT_TRUTH_TYPES = (
    "unit_boundary",
    "joint_cross",
    "void",
    "contact_loss",
    "contact_regain",
    "rod_joint_loss",
    "supply_drop",
    "backpressure_rise",
    "clearing_loss",
    "sensor_fault",
)

EVENT_TRUTH = TableSchema(
    "event_truth",
    "truth",
    "truth/event_truth.csv",
    ("event_id",),
    (
        _key("event_id", "int"),
        _c("hole_id", "str", nullable=False),
        _c("pass_id", "int"),
        _c("md_start_m", unit="m"),
        _c("md_end_m", unit="m"),
        _c("type", "str", nullable=False),
        _c("cause", "str"),
        _c("channel", "str"),
        _c("magnitude"),
    ),
)

# Instantaneous true quantities at the time of each sample (docs/DATA_CONTRACT.md §4).
SAMPLE_TRUTH = TableSchema(
    "sample_truth",
    "truth",
    "truth/sample_truth.csv",
    ("hole_id", "pass_id", "t_s", "seq"),
    (
        *_SAMPLE_KEY,
        _c("x_bit_m", unit="m"),
        _c("h_bottom_m", unit="m"),
        _c("wob_true_N", unit="N"),
        _c("torque_bit_true_Nm", unit="Nm"),
        _c("torque_head_true_Nm", unit="Nm"),
        _c("rot_speed_true_rad_s", unit="rad/s"),
        _c("rop_true_m_s", unit="m/s"),
        _c("e_abs_J", unit="J", required=False),
        _c("eta_contact", required=False),
        _c("eta_clear"),
        _c("m_cut_kg", unit="kg"),
        _c("wear_w"),
        _c("dp_hammer_Pa", unit="Pa", required=False),
        _c("state_true", "str"),
    ),
)

# True hole paths, written when the deviation is on (docs/DATA_CONTRACT.md §4).
SURVEY_TRUTH = TableSchema(
    "survey_truth",
    "truth",
    "truth/survey_truth.csv",
    ("hole_id", "md_m"),
    (
        _key("hole_id"),
        _key("md_m", "float", "m"),
        _c("theta_deg", unit="deg"),
        _c("az_deg", unit="deg"),
        _c("e_m", unit="m"),
        _c("n_m", unit="m"),
        _c("u_m", unit="m"),
        _c("sigma_deg", unit="deg"),
    ),
)

JOINT_KINDS = ("joint", "thin_layer")

# Finite joint planes and thin layers placed analytically (docs/DATA_CONTRACT.md §4).
JOINTS = TableSchema(
    "joints",
    "truth",
    "truth/joints.csv",
    ("joint_id",),
    (
        _key("joint_id"),
        _c("kind", "str", nullable=False),
        _c("center_e_m", unit="m"),
        _c("center_n_m", unit="m"),
        _c("center_u_m", unit="m"),
        _c("normal_e"),
        _c("normal_n"),
        _c("normal_u"),
        _c("radius_m", unit="m"),
        _c("thickness_m", unit="m"),
        _c("filling", "str"),
        _c("unit_name", "str"),
    ),
)

TOOL_TRUTH = TableSchema(
    "tool_truth",
    "truth",
    "truth/tool_truth.csv",
    ("run_id",),
    (
        _key("run_id"),
        _c("wear_w_end"),
        _c("eta_wear_end"),
        _c("bit_d_true_m", unit="m"),
        _c("bit_life_m", unit="m"),
    ),
)

# Written by tools outside this repository (docs/DATA_CONTRACT.md §3.9): the format
# only. Every CSV file below ``prediction/`` holds rows of this table.
PREDICTION_DIR = "prediction"
PREDICTION = TableSchema(
    "prediction",
    "prediction",
    f"{PREDICTION_DIR}/*.csv",
    ("model_id", "hole_id", "pass_id", "from_md_m", "to_md_m", "target"),
    (
        _key("model_id"),
        _key("hole_id"),
        _key("pass_id", "int"),
        _key("from_md_m", "float", "m"),
        _key("to_md_m", "float", "m"),
        _key("target"),
        _c("value"),
        _c("lower", required=False),
        _c("upper", required=False),
        _c("out_of_range", "bool", required=False),
        _c("withheld_reason", "str", required=False),
        _c("input_version", "str", required=False),
    ),
)

SCHEMAS: dict[str, TableSchema] = {
    s.name: s
    for s in (
        RIG_CONFIG,
        HOLE,
        SURVEY,
        TOOL_RUN,
        EVENT,
        INTERVAL,
        LABEL,
        INTERVAL_TRUTH,
        EVENT_TRUTH,
        TOOL_TRUTH,
        SAMPLE,
        SAMPLE_TRUTH,
        JOINTS,
        SURVEY_TRUTH,
        PREDICTION,
    )
}
# Tables that only some runs write: the time log, what the time-domain engine adds and
# the true paths of a run with deviation.
TIME_TABLES: tuple[str, ...] = ("sample", "sample_truth", "joints", "survey_truth")
LOG_TABLES: tuple[str, ...] = tuple(
    n for n, s in SCHEMAS.items() if s.side == "log" and n not in TIME_TABLES
)
TRUTH_TABLES: tuple[str, ...] = tuple(
    n for n, s in SCHEMAS.items() if s.side == "truth" and n not in TIME_TABLES
)
OPTIONAL_TABLES: tuple[str, ...] = ("label", *TIME_TABLES)

# Identifier, position and kind columns that measured and truth tables share by design.
# No other column name may appear on both sides (docs/DATA_CONTRACT.md §1).
SHARED_COLUMNS: frozenset[str] = frozenset(
    {
        "hole_id",
        "pass_id",
        "from_md_m",
        "to_md_m",
        "config_id",
        "run_id",
        "event_id",
        "md_start_m",
        "md_end_m",
        "type",
        "t_s",
        "seq",
    }
)


def ordered_columns(schema: TableSchema, present: list[str]) -> list[str]:
    """Columns of a table in contract order: schema columns that are present, with the
    installed channels after ``channels_after``. Raises on a column the schema does
    not know."""
    known = set(schema.column_names)
    channels = [name for name in present if name not in known]
    unknown = [name for name in channels if schema.column(name) is None]
    if unknown:
        raise ValueError(f"table '{schema.name}': unknown columns {unknown}")
    rank = {name: i for i, name in enumerate(MEASURED_ORDER)}
    channels.sort(key=lambda name: (rank.get(name, len(rank)), name))
    out: list[str] = []
    placed = False
    for column in schema.columns:
        if column.name == schema.channels_before and not placed:
            out.extend(channels)
            placed = True
        if column.name in present:
            out.append(column.name)
        if column.name == schema.channels_after and column.name in present and not placed:
            out.extend(channels)
            placed = True
    if not placed:
        out.extend(channels)
    return out


def conform(name: str, frame: pd.DataFrame) -> pd.DataFrame:
    """Frame with the columns in contract order and the column types of the schema.

    Required columns that are missing are added blank. Integer columns become nullable
    integers, so that a blank stays a blank; an empty text is a blank too.
    """
    schema = SCHEMAS[name]
    blank: dict[str, pd.Series] = {}
    for column in schema.columns:
        if column.required and column.name not in frame.columns:
            value = pd.NA if column.dtype in ("str", "int") else float("nan")
            blank[column.name] = pd.Series(
                value, index=frame.index, dtype=object if value is pd.NA else float
            )
    # The columns are converted one by one and put together once: setting them one at a
    # time in a wide frame (the time log has some sixty) took most of the time.
    data: dict[str, pd.Series] = {}
    for col_name in ordered_columns(schema, [*frame.columns, *blank]):
        column = schema.column(col_name)
        assert column is not None
        values = blank[col_name] if col_name in blank else frame[col_name]
        if column.dtype == "int":
            data[col_name] = values.astype("Int64")
        elif column.dtype == "float":
            data[col_name] = values.astype(float)
        elif column.dtype == "bool":
            data[col_name] = values.astype(bool)
        else:
            text = values.astype(object)
            data[col_name] = text.where(text.notna() & (text != ""), None)
    return pd.DataFrame(data, index=frame.index).reset_index(drop=True)


def empty(name: str) -> pd.DataFrame:
    """Empty table with the required columns."""
    return conform(name, pd.DataFrame())


def validate(name: str, frame: pd.DataFrame, check_key: bool = True) -> list[str]:
    """Problems of a table against its schema; an empty list means it conforms.

    ``check_key=False`` leaves repeated keys to the caller."""
    schema = SCHEMAS[name]
    problems: list[str] = []
    for column in schema.columns:
        if column.required and column.name not in frame.columns:
            problems.append(f"{name}: required column '{column.name}' is missing")
    for col_name in frame.columns:
        column = schema.column(col_name)
        if column is None:
            problems.append(f"{name}: unknown column '{col_name}'")
            continue
        series = frame[col_name]
        if not column.nullable and series.isna().any():
            problems.append(f"{name}.{col_name}: {int(series.isna().sum())} blank values")
        values = series.dropna()
        if column.dtype == "float":
            ok = pdt.is_numeric_dtype(series) and not pdt.is_bool_dtype(series)
        elif column.dtype == "int":
            ok = pdt.is_integer_dtype(series) or (
                pdt.is_numeric_dtype(series) and bool((values == values.round()).all())
            )
        elif column.dtype == "bool":
            ok = pdt.is_bool_dtype(series)
        else:
            ok = bool(values.map(lambda v: isinstance(v, str)).all())
        if not ok:
            problems.append(f"{name}.{col_name}: expected {column.dtype}, found {series.dtype}")
    if check_key and all(k in frame.columns for k in schema.key):
        duplicated = int(frame.duplicated(list(schema.key)).sum())
        if duplicated:
            problems.append(f"{name}: {duplicated} rows repeat the key {schema.key}")
    return problems
