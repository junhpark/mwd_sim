"""Check a scenario given as text and report every problem with its field path
(docs/PHASE4.md, design 3: ``POST /api/scenarios/validate``).

The checks themselves are those of ``mwd-sim validate``: the pydantic models, the
operating limits of every equipment configuration, the holes against the rock grid and
the hole names of actions, commands and injections. This module only gathers the
results in one shape.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from math import isfinite
from typing import Any

import yaml
from pydantic import ValidationError

from mwd_sim import units
from mwd_sim.config import EquipmentEntry, Scenario
from mwd_sim.drilling.pattern import Hole
from mwd_sim.equipment.rig_config import Bound, RigConfig, setting_window

MAX_SCENARIO_BYTES = 1_000_000  # a scenario is a few kB; more is not a scenario

_PATH = re.compile(r"[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_0-9]+|\[\d+\])*")
_ENTRY = re.compile(r"equipment\[(\d+)\](?: \([^)]*\))?: ")
_TOP = frozenset(Scenario.model_fields) | {"seed"}
_IN_ENTRY = frozenset(EquipmentEntry.model_fields)


def _dotted(path: str) -> str:
    """``operation.commands[3].rpm`` -> ``operation.commands.3.rpm``."""
    return re.sub(r"\[(\d+)\]", r".\1", path)


def _lift(message: str, heads: frozenset[str]) -> tuple[str, str]:
    """A field path at the start of a message, if its first name is one of ``heads``:
    ``("control.rpm", "rotation speed 500 rpm is above ...")``. Without one, an empty
    path and the message unchanged."""
    match = _PATH.match(message)
    if match is None or re.split(r"[.\[]", match.group())[0] not in heads:
        return "", message
    rest = message[match.end() :]
    if rest.startswith(": "):
        return _dotted(match.group()), rest[2:]
    return _dotted(match.group()), message


def locate(message: str) -> tuple[str, str]:
    """Field path and text of an error raised for the scenario as a whole, such as
    ``equipment[0] (R1-A): control.rpm: rotation speed ... is above the limit``."""
    message = message.removeprefix("Value error, ")
    entry = _ENTRY.match(message)
    if entry is not None:
        base = f"equipment.{entry.group(1)}"
        path, text = _lift(message[entry.end() :], _IN_ENTRY)
        return (f"{base}.{path}" if path else base), text
    return _lift(message, _TOP)


def problems(error: Exception) -> list[dict[str, str]]:
    """Problems of a scenario as ``{"loc": "a.0.b", "msg": ...}``."""
    if isinstance(error, ValidationError):
        out = []
        for item in error.errors():
            loc = ".".join(str(part) for part in item["loc"])
            msg = item["msg"].removeprefix("Value error, ")
            if item["type"] == "value_error":
                # A check of a whole section names the field in its text.
                inner, text = locate(msg) if not loc else _lift(msg, _section_fields(loc))
                if inner:
                    loc, msg = (f"{loc}.{inner}" if loc else inner), text
            out.append({"loc": loc, "msg": msg})
        return out
    loc, msg = locate(str(error))
    return [{"loc": loc, "msg": msg}]


def _section_fields(loc: str) -> frozenset[str]:
    """Field names of the equipment entry, for errors raised by one entry."""
    return _IN_ENTRY if re.fullmatch(r"equipment\.\d+", loc) else frozenset()


@dataclass
class ScenarioCheck:
    """Outcome of checking a scenario text."""

    errors: list[dict[str, str]] = field(default_factory=list)
    cfg: Scenario | None = None
    holes: list[Hole] | None = None
    rigs: list[RigConfig] | None = None

    @property
    def ok(self) -> bool:
        return not self.errors


def parse_yaml(text: str) -> Any:
    """``yaml.safe_load`` of a scenario text; raises ValueError with the place of a
    syntax error, or if the text is too long or not a mapping."""
    if len(text.encode("utf-8")) > MAX_SCENARIO_BYTES:
        raise ValueError(f"the scenario is larger than {MAX_SCENARIO_BYTES // 1000} kB")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        problem = getattr(error, "problem", None) or "not valid YAML"
        raise ValueError(f"YAML: {problem}{where}") from error
    if not isinstance(data, dict):
        raise ValueError("the scenario must be a YAML mapping at the top level")
    return data


def check_scenario(text: str) -> ScenarioCheck:
    """Validate a scenario text the way ``mwd-sim validate`` validates a file."""
    from mwd_sim.engine.run import plan_holes

    try:
        cfg = Scenario.model_validate(parse_yaml(text))
        rigs = cfg.rig_configs()
        holes = plan_holes(cfg, rigs)
    except (ValidationError, ValueError) as error:
        return ScenarioCheck(errors=problems(error))
    return ScenarioCheck(cfg=cfg, holes=holes, rigs=rigs)


# ------------------------------------------------------------------------ limits


def _finite(value: float, scale: float) -> float | None:
    return float(f"{value * scale:.6g}") if isfinite(value) and value > 0 else None


def _bound(bound: Bound | None, scale: float) -> tuple[float | None, str | None]:
    if bound is None:
        return None, None
    return float(f"{bound.value * scale:.6g}"), bound.source


def config_limits(rig: RigConfig) -> dict[str, Any]:
    """Operating limits of one equipment configuration in the units of the scenario
    fields that they bound, for showing next to the inputs. A side without a limit
    is None."""
    limits = rig.limits
    window = setting_window(rig)
    to_rpm = units.S_PER_MIN / units.RAD_PER_REV
    to_bar = 1.0 / units.PA_PER_BAR

    def row(name: str, unit: str, low: Bound | None, high: Bound | None, scale: float) -> dict:
        (lo, lo_source), (hi, hi_source) = _bound(low, scale), _bound(high, scale)
        return {
            "field": f"control.{name}",
            "unit": unit,
            "low": lo,
            "high": hi,
            "low_source": lo_source,
            "high_source": hi_source,
        }

    feed_low, feed_high = window["feed_pressure_pa"]
    settings = [
        row("feed_force_kn", "kN", limits.feed_force_min_n, limits.feed_force_max_n, 1e-3),
        {
            # The feed force limits as supply pressures of the nominal mechanism.
            "field": "control.feed_pressure_bar",
            "unit": "bar",
            "low": _finite(feed_low, to_bar),
            "high": _finite(feed_high, to_bar),
            "low_source": limits.feed_force_min_n.source if limits.feed_force_min_n else None,
            "high_source": limits.feed_force_max_n.source if limits.feed_force_max_n else None,
        },
        row("rpm", "rpm", limits.rot_speed_min_rad_s, limits.rot_speed_max_rad_s, to_rpm),
    ]
    if rig.method != "ROTARY":
        settings.append(
            row(
                "percussion_pressure_bar",
                "bar",
                limits.impact_pressure_min_pa,
                limits.impact_pressure_max_pa,
                to_bar,
            )
        )
    torque, torque_source = _bound(limits.torque_max_nm, 1.0)
    power, power_source = _bound(limits.rot_power_max_w, 1e-3)
    return {
        "config_id": rig.config_id,
        "method": rig.method,
        "profile": rig.profile.profile if rig.profile else None,
        "tool_id": rig.tool.tool_id if rig.tool else None,
        "settings": settings,
        "torque_max_nm": torque,
        "torque_max_source": torque_source,
        "rot_power_max_kw": power,
        "rot_power_max_source": power_source,
        "assumed": sorted(k for k, v in rig.provenance.items() if v["assumed"]),
    }
