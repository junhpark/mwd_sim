"""Inputs while a hole runs and manual control (docs/PHASE4.md, work item 2):
commands by time, settings of the operator, mode changes, and the session whose
scenario plays it back byte for byte."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import yaml
from pydantic import ValidationError

from mwd_sim.config import CommandConfig, Scenario
from mwd_sim.contract.writer import write_run
from mwd_sim.engine import run_scenario
from mwd_sim.engine.run import RunResult
from mwd_sim.engine.session import ManualSession

from .conftest import SCENARIO_DIR

Script = list[tuple[float, dict[str, Any]]]


def drift_raw(holes: int = 1, length_m: float = 2.0) -> dict[str, Any]:
    """Horizontal top-hammer holes of the drift example."""
    text = (SCENARIO_DIR / "drift_percussive_time.yaml").read_text(encoding="utf-8")
    raw = yaml.safe_load(text)
    raw["pattern"].update(n_horizontal=holes, n_vertical=1, hole_length_m=length_m)
    raw["output"] = {"plots": False}
    return raw


def bench_raw(holes: int = 1, length_m: float = 3.0) -> dict[str, Any]:
    """Vertical rotary holes of the bench example."""
    text = (SCENARIO_DIR / "bench_rotary_time.yaml").read_text(encoding="utf-8")
    raw = yaml.safe_load(text)
    raw["pattern"].update(rows=1, cols=holes, hole_length_m=length_m)
    raw["output"] = {"plots": False}
    return raw


def with_commands(raw: dict[str, Any], commands: list[dict[str, Any]]) -> Scenario:
    raw = copy.deepcopy(raw)
    raw.setdefault("operation", {})["commands"] = commands
    return Scenario.model_validate(raw)


def csv_bytes(result: RunResult, out: Path) -> dict[str, bytes]:
    """Every CSV file of a run, by its path below the output directory."""
    write_run(result, out, plots=False)
    return {p.relative_to(out).as_posix(): p.read_bytes() for p in sorted(out.rglob("*.csv"))}


def play(session: ManualSession, script: Script, chunk_s: float) -> None:
    """Advance a session in chunks and submit each command at its time on the clock
    of the hole in progress. A time of ``inf`` waits for the hole to end."""
    clock = 0.0
    for t_s, command in script:
        while clock < t_s - 1e-9:
            step = min(chunk_s, t_s - clock)
            clock += step
            if not session.advance(step):
                clock = 0.0
                break
        if command:
            session.submit(command)


MIXED: Script = [
    (70.0, {"type": "set", "feed_pressure_bar": 50, "rpm": 160, "percussion_pressure_bar": 150}),
    (80.0, {"type": "flush_only", "duration_s": 6}),
    (82.0, {"type": "stop", "duration_s": 3}),  # not taken: the hole is flushing
    (95.0, {"type": "stop", "duration_s": 4}),
    (110.0, {"type": "mode", "mode": "const_rop", "rop_m_per_min": 0.9}),
    (130.0, {"type": "reenter"}),
    (float("inf"), {}),  # the first hole runs to its end
    (25.0, {"type": "set", "rpm": 150}),
    (40.0, {"type": "abort", "reason": "stopped"}),
]


def mixed_session(chunk_s: float = 1.0) -> ManualSession:
    session = ManualSession(Scenario.model_validate(drift_raw(holes=2)))
    play(session, MIXED, chunk_s)
    session.advance(1.0)  # the abort ends the second hole
    return session


@pytest.fixture(scope="module")
def mixed() -> ManualSession:
    session = mixed_session()
    session.finish()
    return session


# ------------------------------------------------------------- commands by time


def test_settings_replace_the_planned_commands() -> None:
    commands = [
        {"hole_id": "H001", "t_s": 80.0, "type": "set", "feed_pressure_bar": 40, "rpm": 150}
    ]
    result = run_scenario(with_commands(drift_raw(), commands))
    sample = result.log["sample"]
    t = sample["t_s"].to_numpy()
    drilling = sample["state"].to_numpy() == "DRILL"
    before, after = drilling & (t > 70) & (t < 80), drilling & (t > 85) & (t < 95)
    assert before.sum() > 50 and after.sum() > 50
    assert sample["feed_cmd"][before].mean() == pytest.approx(60e5, rel=0.15)
    # From the first controller period after the command the plan no longer counts.
    assert np.allclose(sample["feed_cmd"][after], 40e5)
    assert np.allclose(sample["rpm_cmd"][after], 150.0)
    assert sample["rop_m_s"][after].mean() < 0.9 * sample["rop_m_s"][before].mean()
    assert result.commands == [
        {"hole_id": "H001", "t_s": 80.0, "type": "set", "taken": True, "note": ""}
    ]


def test_a_command_takes_effect_at_the_first_controller_period_after_its_time() -> None:
    cfg = with_commands(
        drift_raw(), [{"hole_id": "H001", "t_s": 80.003, "type": "flush_only", "duration_s": 5}]
    )
    result = run_scenario(cfg)
    events = result.log["event"]
    flush = events[events["type"] == "flush_only"].iloc[0]
    period = cfg.engine.control_dt_s
    assert 80.003 <= flush["t_start_s"] < 80.003 + period
    assert flush["t_start_s"] / period == pytest.approx(round(flush["t_start_s"] / period))
    assert flush["t_end_s"] - flush["t_start_s"] == pytest.approx(5.0, abs=period)


def test_the_engine_cuts_settings_to_the_limits() -> None:
    session = ManualSession(Scenario.model_validate(drift_raw()))
    limits = session.limits()
    session.advance(70.0)
    # Past the session, straight into the engine.
    run = session.run
    assert run is not None
    run.submit(CommandConfig(hole_id="H001", t_s=70.0, type="set", feed_pressure_bar=900, rpm=2000))
    session.advance(15.0)
    assert run.settings["feed_pressure_pa"] == limits["feed_pressure_pa"][1]
    assert run.settings["omega_rad_s"] == limits["omega_rad_s"][1]
    assert run.command_log[-1]["taken"]
    assert "cut to the operating limits" in run.command_log[-1]["note"]
    sample = session.finish().log["sample"]
    late = sample[(sample["t_s"] > 75) & (sample["state"].isin(["DRILL", "LIMIT"]))]
    assert len(late) > 20
    assert late["feed_cmd"].max() <= limits["feed_pressure_pa"][1] * (1 + 1e-12)
    assert late["rpm_cmd"].max() <= limits["omega_rad_s"][1] * 30 / np.pi * (1 + 1e-12)


def test_the_session_records_settings_as_it_cut_them() -> None:
    session = ManualSession(Scenario.model_validate(drift_raw()))
    limits = session.limits()
    session.advance(70.0)
    recorded = session.submit(
        {"type": "set", "feed_pressure_bar": 900, "rpm": 2000, "percussion_pressure_bar": 900}
    )
    values = recorded.values()
    for name, (_, high) in limits.items():
        assert values[name] <= high
        assert values[name] == pytest.approx(high, rel=1e-12)
    assert recorded.percussion_pressure_bar == pytest.approx(220.0)
    session.advance(10.0)
    result = session.finish()
    replay = run_scenario(session.scenario())  # valid: nothing is outside the limits
    assert replay.log["sample"].equals(result.log["sample"])
    assert all(command["note"] == "" for command in result.commands)


def test_a_mode_change_shows_in_the_time_log() -> None:
    commands = [
        {"hole_id": "H001", "t_s": 80.0, "type": "mode", "mode": "const_rop", "rop_m_per_min": 0.8}
    ]
    result = run_scenario(with_commands(drift_raw(), commands))
    sample = result.log["sample"]
    assert set(sample["mode"][sample["t_s"] <= 80.0]) == {"const_feed_force"}
    assert set(sample["mode"][sample["t_s"] > 80.1]) == {"const_rop"}
    # The feed does not jump when the mode changes; it then holds the target rate.
    around = sample[(sample["t_s"] > 79.5) & (sample["t_s"] < 80.5)]["feed_cmd"].to_numpy()
    assert np.abs(np.diff(around)).max() < 0.02 * around.mean()
    late = sample[(sample["t_s"] > 110) & (sample["state"] == "DRILL")]
    assert late["rop_m_s"].mean() == pytest.approx(0.8 / 60, rel=0.05)


def test_rotary_settings_and_modes() -> None:
    session = ManualSession(Scenario.model_validate(bench_raw()))
    assert "percussion_pressure_pa" not in session.limits()
    with pytest.raises(ValueError, match="not a setting of method ROTARY"):
        session.advance(1.0)
        session.submit({"type": "set", "percussion_pressure_bar": 100})
    with pytest.raises(ValueError, match="needs a reference pressure"):
        session.submit({"type": "mode", "mode": "rot_pressure_feed"})
    session.advance(59.0)
    session.submit({"type": "set", "rpm": 80})
    session.advance(30.0)
    session.submit({"type": "mode", "mode": "rot_pressure_feed", "rot_pressure_bar": 60})
    session.advance(60.0)
    result = session.finish()
    sample = result.log["sample"]
    assert np.allclose(sample["rpm_cmd"][(sample["t_s"] > 62) & (sample["t_s"] < 90)], 80.0)
    assert list(dict.fromkeys(sample["mode"])) == ["const_feed_force", "rot_pressure_feed"]
    replay = run_scenario(session.scenario())
    assert replay.log["sample"].equals(sample)


# ------------------------------------------------------------------ the session


def test_the_scenario_of_a_session_plays_it_back(mixed: ManualSession, tmp_path: Path) -> None:
    result = mixed.finish()
    scenario = mixed.scenario()
    assert [c.type for c in scenario.operation.commands] == [
        "set",
        "flush_only",
        "stop",
        "stop",
        "mode",
        "reenter",
        "set",
        "abort",
    ]
    assert scenario.pattern.type == "face_parallel"  # both holes were started
    # Through a file, as the workspace will keep it.
    path = tmp_path / "scenario.yaml"
    # The order of the keys is kept: the rock units are numbered in their order.
    data = scenario.model_dump(mode="json", exclude_unset=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    replay = run_scenario(Scenario.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))))
    ours, theirs = csv_bytes(result, tmp_path / "a"), csv_bytes(replay, tmp_path / "b")
    assert sorted(ours) == sorted(theirs)
    assert "log/sample.csv" in ours and "truth/sample_truth.csv" in ours
    for name in ours:
        assert ours[name] == theirs[name], name
    assert replay.commands == result.commands
    hole = result.log["hole"].set_index("hole_id")
    assert hole.loc["H001", "end_reason"] == "planned_depth"
    assert hole.loc["H002", "end_reason"] == "stopped"
    kinds = set(result.log["event"]["type"])
    assert {"flush_only", "stop", "reentry"} <= kinds


def test_commands_that_cannot_be_taken_are_dropped_the_same_way(mixed: ManualSession) -> None:
    result = mixed.finish()
    dropped = [c for c in result.commands if not c["taken"]]
    assert dropped == [
        {
            "hole_id": "H001",
            "t_s": 82.0,
            "type": "stop",
            "taken": False,
            "note": "not taken in state FLUSH_ONLY",
        }
    ]
    assert run_scenario(mixed.scenario()).commands == result.commands
    stops = result.log["event"][result.log["event"]["type"] == "stop"]
    assert len(stops) == 1 and stops["t_start_s"].iloc[0] == pytest.approx(95.0)


@pytest.mark.parametrize("chunk_s", [0.1, 7.3])
def test_the_chunk_length_does_not_change_the_result(
    mixed: ManualSession, chunk_s: float, tmp_path: Path
) -> None:
    other = mixed_session(chunk_s)
    ours = csv_bytes(mixed.finish(), tmp_path / "a")
    theirs = csv_bytes(other.finish(), tmp_path / "b")
    for name in ours:
        assert ours[name] == theirs[name], name
    assert other.scenario() == mixed.scenario()


def test_a_session_that_stops_after_one_of_two_holes(tmp_path: Path) -> None:
    session = ManualSession(Scenario.model_validate(drift_raw(holes=2)), auto_next=False)
    assert session.advance(1.0) is False  # nothing starts by itself
    assert session.next_hole().hole_id == "H001"  # type: ignore[union-attr]
    session.advance(20.0)
    session.submit({"type": "set", "feed_pressure_bar": 55})
    while session.advance(10.0):
        pass
    assert (session.holes_done, session.remaining) == (1, 1)
    result = session.finish()
    scenario = session.scenario()
    assert scenario.pattern.type == "hole_list"
    assert [hole.hole_id for hole in scenario.pattern.holes] == ["H001"]  # type: ignore[union-attr]
    assert result.log["hole"]["hole_id"].tolist() == ["H001"]
    assert set(result.log["survey"]["hole_id"]) == {"H001"}
    replay = run_scenario(scenario)
    ours, theirs = csv_bytes(result, tmp_path / "a"), csv_bytes(replay, tmp_path / "b")
    assert sorted(ours) == sorted(theirs)
    for name in ours:
        assert ours[name] == theirs[name], name
    with pytest.raises(ValueError, match="finished"):
        session.advance(1.0)


def test_finishing_aborts_the_hole_in_progress() -> None:
    session = ManualSession(Scenario.model_validate(drift_raw(holes=2)))
    session.advance(33.3)
    result = session.finish()
    assert result.log["hole"]["end_reason"].tolist() == ["stopped"]
    (command,) = result.commands
    assert command == {"hole_id": "H001", "type": "abort", "taken": True, "note": ""} | {
        "t_s": pytest.approx(33.3)
    }
    assert result.log["hole"]["t_end_s"].iloc[0] == pytest.approx(33.3, abs=0.11)
    assert session.finish() is result


def test_a_session_without_commands_is_the_scenario(tmp_path: Path) -> None:
    cfg = Scenario.model_validate(drift_raw(holes=2))
    session = ManualSession(cfg)
    seen: list[dict[str, Any]] = []
    session.on_sample = seen.append
    while session.advance(13.0) or session.remaining:
        pass
    result = session.finish()
    assert session.scenario() == cfg
    ours, theirs = csv_bytes(result, tmp_path / "a"), csv_bytes(run_scenario(cfg), tmp_path / "b")
    for name in ours:
        assert ours[name] == theirs[name], name
    assert len(seen) == len(result.log["sample"])


def test_a_fan_is_drilled_as_its_hole_list(tmp_path: Path) -> None:
    raw = drift_raw()
    raw["pattern"] = {
        "type": "fan",
        "collar_m": [2.0, 3.0, 2.2],
        "plane_az_deg": 90.0,
        "angles_deg": [80.0, 97.0, 113.0],
        "hole_length_m": 1.5,
    }
    session = ManualSession(Scenario.model_validate(raw))
    while session.advance(20.0):
        pass
    session.advance(15.0)
    result = session.finish()  # the second hole is aborted, the third is not started
    assert result.log["hole"]["hole_id"].tolist() == ["H001", "H002"]
    replay = run_scenario(session.scenario())
    ours, theirs = csv_bytes(result, tmp_path / "a"), csv_bytes(replay, tmp_path / "b")
    for name in ours:
        assert ours[name] == theirs[name], name


def test_sessions_need_the_time_domain_and_one_configuration() -> None:
    raw = drift_raw()
    raw["engine"] = {"kind": "quasi_static", "dz_m": 0.02}
    raw["equipment"][0]["logger"] = {"log_mode": "depth"}
    with pytest.raises(ValueError, match="time_domain"):
        ManualSession(Scenario.model_validate(raw))
    raw = drift_raw(holes=2)
    second = copy.deepcopy(raw["equipment"][0])
    second["config_id"] = "J1-B2"
    second["boom_id"] = "B2"
    raw["equipment"].append(second)
    with pytest.raises(ValueError, match="one configuration"):
        ManualSession(Scenario.model_validate(raw))


def test_commands_need_a_hole_in_progress() -> None:
    session = ManualSession(Scenario.model_validate(drift_raw()), auto_next=False)
    with pytest.raises(ValueError, match="no hole is in progress"):
        session.submit({"type": "reenter"})
    session.next_hole()
    with pytest.raises(ValueError, match="still in progress"):
        session.next_hole()
    with pytest.raises(ValidationError, match="needs duration_s"):
        session.submit({"type": "stop"})


# ---------------------------------------------------------------- configuration


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ({"type": "set"}, "needs one of"),
        ({"type": "set", "rpm": 100, "duration_s": 3}, "does not take"),
        ({"type": "mode"}, "needs mode"),
        ({"type": "flush_only"}, "needs duration_s"),
        ({"type": "abort", "reason": "tired"}, "reason of an abort"),
        ({"type": "reenter", "rpm": 100}, "does not take"),
    ],
)
def test_commands_are_checked_field_by_field(command: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        with_commands(drift_raw(), [{"hole_id": "H001", "t_s": 1.0} | command])


def test_commands_need_the_time_domain_engine() -> None:
    raw = drift_raw()
    raw["engine"] = {"kind": "quasi_static", "dz_m": 0.02}
    raw["equipment"][0]["logger"] = {"log_mode": "depth"}
    with pytest.raises(ValidationError, match=r"operation\.commands\[0\]"):
        with_commands(raw, [{"hole_id": "H001", "t_s": 1.0, "type": "reenter"}])


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ({"hole_id": "H009", "type": "reenter"}, r"commands\[0\]\.hole_id 'H009' is not a hole"),
        (
            {"hole_id": "H001", "type": "set", "feed_pressure_bar": 400},
            r"commands\[0\]\.feed_pressure_bar: 400 bar is outside the operating limits",
        ),
        (
            {"hole_id": "H001", "type": "set", "rpm": 900},
            r"commands\[0\]\.rpm: 900 rpm is outside the operating limits",
        ),
        (
            {"hole_id": "H001", "type": "mode", "mode": "const_rop"},
            r"commands\[0\]\.rop_m_per_min: mode const_rop needs a target rate",
        ),
    ],
)
def test_commands_are_checked_against_the_run(command: dict[str, Any], message: str) -> None:
    cfg = with_commands(drift_raw(), [{"t_s": 5.0} | command])
    with pytest.raises(ValueError, match=message):
        run_scenario(cfg)


def test_run_scenario_reports_every_finished_hole() -> None:
    seen: list[tuple[int, int]] = []
    result = run_scenario(
        Scenario.model_validate(drift_raw(holes=3, length_m=0.6)),
        progress=lambda done, total: seen.append((done, total)),
    )
    assert seen == [(1, 3), (2, 3), (3, 3)]
    assert isinstance(result.log["hole"], pd.DataFrame) and len(result.log["hole"]) == 3
