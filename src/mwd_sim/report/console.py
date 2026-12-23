"""The gauges of the operator's console (docs/PHASE5.md, design 5).

A pure function of an equipment configuration: which channels have a gauge, the range
of each scale and its bands. The bounds of the bands are the operating limits of the
configuration (``equipment.rig_config.setting_window``, the torque limit, the supply
pressure of the profile); the screen draws them and computes nothing.

Numbers are in the display unit of the channel (``measurement.channels.field_unit``),
with the coefficients of ``shown = stored * factor + offset`` beside them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import floor, isfinite, log10
from typing import Any

from mwd_sim import units
from mwd_sim.equipment.rig_config import RigConfig, setting_window
from mwd_sim.measurement.channels import CHANNELS, field_unit
from mwd_sim.report.view import six

# Channel, label, and the operator's setting that the gauge belongs to.
_COMMON: tuple[tuple[str, str, str | None], ...] = (
    ("rop_m_s", "Penetration rate", None),
    ("p_feed_A", "Feed pressure", "feed_pressure_bar"),
    ("p_rot_in", "Rotation pressure", None),
    ("rpm", "Rotation speed", "rpm"),
)
_PERCUSSION = ("p_perc", "Percussion pressure", "percussion_pressure_bar")
_AIR = ("air_p", "Air pressure", None)
_AIR_DTH = ("air_p", "Air pressure", "percussion_pressure_bar")

# Every channel that can have a gauge.
GAUGE_CHANNELS: tuple[tuple[str, str, str | None], ...] = (*_COMMON, _PERCUSSION, _AIR)

# Full scale of the penetration rate gauge by method, m/s. A drawing value: there is
# no limit on the rate itself, and the feed speed limit is far above drilling rates.
_RATE_FULL_SCALE_M_S = {"ROTARY": 2.0 / 60.0, "TH": 3.0 / 60.0, "DTH": 1.5 / 60.0}
# The scale ends this far above the upper limit, on a round number.
_HEADROOM = 1.25
_STEPS = (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0)

# The warning lamp is lit in these states and while one of these events is open.
WARNING_STATES = ("LIMIT", "ANTI_JAM", "FAULT")
WARNING_EVENTS = ("logger_gap", "clock_reset", "depth_jump", "value_frozen")


def round_up(value: float) -> float:
    """The smallest of 1, 1.5, 2, 2.5, 3, 4, 5, 6, 8 times a power of ten that is not
    below ``value``."""
    if value <= 0:
        return 1.0
    power = 10.0 ** floor(log10(value))
    for step in _STEPS:
        if step * power >= value * (1.0 - 1e-9):
            return step * power
    return 10.0 * power


def _bands(low: float, high: float | None, top: float) -> list[dict[str, Any]]:
    """Bands of a scale from 0 to ``top``: below the lower limit, inside the limits,
    above the upper limit. A side without a limit has no band of its own."""
    bands: list[dict[str, Any]] = []
    if low > 0.0:
        bands.append({"kind": "low", "low": 0.0, "high": six(low)})
    inside_to = top if high is None else high
    bands.append({"kind": "normal", "low": six(low), "high": six(inside_to)})
    if high is not None and high < top:
        bands.append({"kind": "limit", "low": six(high), "high": six(top)})
    return bands


def _gauge(
    channel: str,
    label: str,
    setting: str | None,
    low_si: float,
    high_si: float | None,
    full_scale_si: float | None = None,
) -> dict[str, Any]:
    """One gauge. ``low_si`` and ``high_si`` are the limits in the stored unit of the
    channel (None: no upper limit). ``full_scale_si`` is the most that the scale may
    show (the range of the sensor); it ends the scale where there is no upper limit."""
    unit, factor, offset = field_unit(channel)
    low = low_si * factor + offset
    high = None if high_si is None or not isfinite(high_si) else high_si * factor + offset
    sensor_top = None if full_scale_si is None else full_scale_si * factor + offset
    if high is not None and sensor_top is not None and high >= sensor_top:
        high = None  # the limit is beyond what the sensor reads: the scale is the sensor's
    if high is not None:
        top = round_up(high * _HEADROOM)
        if sensor_top is not None:
            top = min(top, sensor_top)
    else:
        assert sensor_top is not None
        top = round_up(sensor_top)
    limited = high is not None or low > 0.0
    return {
        "channel": channel,
        "label": label,
        "unit": unit,
        "factor": factor,
        "offset": offset,
        "kind": "derived" if CHANNELS[channel].origin == "derived" else "measured",
        "setting": setting,
        "min": 0.0,
        "max": six(top),
        "bands": _bands(low, high, top) if limited else [],
    }


def rotation_pressure_limit_pa(rig: RigConfig) -> float | None:
    """Rotation inlet pressure at the torque limit of the configuration: the pressure
    difference of the nominal drive for that torque (eq. H1 inverted) above the return
    pressure. None where the configuration has no torque limit."""
    limit = rig.limits.torque_max_nm
    if limit is None:
        return None
    drive = rig.nominal.rotation
    return limit.value / drive.torque_per_pa + drive.return_pressure_pa


def gauges(rig: RigConfig, channels: Sequence[str]) -> list[dict[str, Any]]:
    """The gauges of a configuration, in the order of the console: penetration rate,
    feed pressure, rotation pressure, rotation speed, and the percussion pressure
    (top hammer) or the air pressure (rotary, DTH). A channel that the configuration
    does not log has no gauge."""
    window = setting_window(rig)
    feed = window["feed_pressure_pa"]
    speed = window["omega_rad_s"]
    rpm_per_rad_s = float(units.rad_s_to_rpm(1.0))
    sensor_top = {name: spec.range[1] for name, spec in rig.sensors.items()}
    rate_top = min(_RATE_FULL_SCALE_M_S[rig.method], rig.limits.feed_speed_max_m_s)
    limits: dict[str, tuple[float, float | None, float | None]] = {
        "rop_m_s": (0.0, None, rate_top),
        "p_feed_A": (feed[0], feed[1], sensor_top.get("p_feed_A")),
        "p_rot_in": (0.0, rotation_pressure_limit_pa(rig), sensor_top.get("p_rot_in")),
        "rpm": (speed[0] * rpm_per_rad_s, speed[1] * rpm_per_rad_s, sensor_top.get("rpm")),
    }
    rows = list(_COMMON)
    if rig.method == "TH":
        low, high = window["percussion_pressure_pa"]
        limits["p_perc"] = (low, high, sensor_top.get("p_perc"))
        rows.append(_PERCUSSION)
    else:
        # The air pressure is logged as an absolute pressure; the limits are gauge pressures.
        if rig.method == "DTH":
            low, high = window["percussion_pressure_pa"]
            rows.append(_AIR_DTH)
        else:
            supply = rig.profile.air_pressure_pa if rig.profile is not None else None
            low, high = 0.0, (supply if supply is not None else float("inf"))
            rows.append(_AIR)
        to_abs = units.gauge_to_abs
        upper = float(to_abs(high)) if isfinite(high) else None
        limits["air_p"] = (float(to_abs(low)) if low > 0.0 else 0.0, upper, sensor_top.get("air_p"))
    return [
        _gauge(channel, label, setting, *limits[channel])
        for channel, label, setting in rows
        if channel in channels
    ]


# Share of the samples of a log that the scale of a gauge without limits must hold:
# the few largest values of a log are often spikes of a sensor.
LOG_SCALE_QUANTILE = 0.99


def log_gauges(highs: Mapping[str, float]) -> list[dict[str, Any]]:
    """The gauges of a time log that has no equipment configuration (a log that was
    brought in): the channels of the console that the log holds, each on a scale that
    ends on a round number above the high values of the log, without bands.
    ``highs`` gives a high value of every channel in its stored unit (the
    ``LOG_SCALE_QUANTILE`` quantile of its samples)."""
    out: list[dict[str, Any]] = []
    for channel, label, _setting in GAUGE_CHANNELS:
        high = highs.get(channel)
        if high is None or not isfinite(high) or high <= 0.0:
            continue
        unit, factor, offset = field_unit(channel)
        out.append(
            {
                "channel": channel,
                "label": label,
                "unit": unit,
                "factor": factor,
                "offset": offset,
                "kind": "derived" if CHANNELS[channel].origin == "derived" else "measured",
                "setting": None,
                "min": 0.0,
                "max": six(round_up((high * factor + offset) * 1.1)),
                "bands": [],
            }
        )
    return out


def console(rig: RigConfig | None, channels: Sequence[str]) -> dict[str, Any]:
    """The console of a configuration: its gauges and what lights the warning lamp.
    Without a configuration (a log that was brought in) there are no gauges."""
    return {
        "gauges": gauges(rig, channels) if rig is not None and channels else [],
        "warning_states": list(WARNING_STATES),
        "warning_events": list(WARNING_EVENTS),
    }
