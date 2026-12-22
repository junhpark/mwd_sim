"""Manual control over the websocket (docs/PHASE4.md, design 5, work item 10)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from mwd_sim.api import create_app
from mwd_sim.api.live import TICK_S, LiveSession
from mwd_sim.config import Scenario
from mwd_sim.engine import run_scenario
from mwd_sim.store import Workspace

from .api_helpers import detail
from .conftest import SCENARIO_DIR
from .test_session import bench_raw, csv_bytes, drift_raw

Message = dict[str, Any]


def text_of(raw: dict[str, Any]) -> str:
    return yaml.safe_dump(raw, sort_keys=False)


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path / "ws", scenario_dirs=[SCENARIO_DIR])


@pytest.fixture
def client(ws: Workspace) -> TestClient:
    return TestClient(create_app(ws))


def open_session(client: TestClient, raw: dict[str, Any], truth: bool = False) -> str:
    response = client.post("/api/sessions", json={"yaml": text_of(raw), "truth": truth})
    assert response.status_code == 201, response.text
    return response.json()["session_id"]


def until(socket: Any, found: Callable[[Message], bool], seen: list[Message]) -> Message:
    """Read messages (they are added to ``seen``) up to the first that ``found`` takes."""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        message = socket.receive_json()
        seen.append(message)
        if found(message):
            return message
    raise AssertionError("the message did not come")


def status_with(**values: Any) -> Callable[[Message], bool]:
    return lambda m: m["type"] == "status" and all(m[k] == v for k, v in values.items())


def test_a_session_is_driven_over_the_websocket_and_its_run_plays_back(
    client: TestClient, ws: Workspace, tmp_path: Path
) -> None:
    session_id = open_session(client, drift_raw(2, 1.0), truth=True)
    seen: list[Message] = []
    with client.websocket_connect(f"/api/sessions/{session_id}/ws") as socket:
        hello = socket.receive_json()
        assert hello["type"] == "hello" and hello["truth"] is True
        assert [s["name"] for s in hello["settings"]] == [
            "feed_pressure_bar",
            "rpm",
            "percussion_pressure_bar",
        ]
        assert all(s["high"] > s["low"] >= 0 for s in hello["settings"])
        assert hello["speeds"] == [1, 5, 20, "max"]
        assert [h["hole_id"] for h in hello["holes"]] == ["H001", "H002"]
        assert hello["hole"]["hole_id"] == "H001" and hello["hole"]["truth"]["units"]
        status = hello["status"]
        assert (status["running"], status["hole_open"], status["t_s"]) == (False, True, 0)
        assert status["settings"] == dict.fromkeys(status["planned"])  # nothing set yet
        assert all(value > 0 for value in status["planned"].values())

        # Nothing moves before the start.
        socket.send_json({"type": "speed", "value": 20})
        assert until(socket, status_with(speed=20), seen)["t_s"] == 0
        socket.send_json({"type": "start"})
        until(socket, lambda m: m["type"] == "status" and m["t_s"] >= 4, seen)
        samples = [m for m in seen if m["type"] == "samples"]
        assert samples and set(samples[0]["values"]) == set(hello["channels"])
        n = len(samples[0]["t_s"])
        assert n == 20  # 2 s of simulated time at 10 Hz
        assert all(len(column) == n for column in samples[0]["values"].values())
        assert len(samples[0]["state"]) == len(samples[0]["rop_m_s"]) == n

        # A setting: recorded as given, cut to the limits where it is outside.
        high = hello["settings"][1]["high"]
        socket.send_json({"type": "set", "rpm": high * 2, "feed_pressure_bar": 50})
        after = until(socket, lambda m: m["type"] == "status", seen)
        assert after["settings"]["rpm"] is None  # takes effect at the next period
        taken = until(socket, lambda m: m["type"] == "event" and "command" in m, seen)
        assert taken["command"]["type"] == "set" and taken["command"]["taken"] is True
        after = until(socket, lambda m: m["type"] == "status", seen)
        assert after["settings"]["feed_pressure_bar"] == 50
        assert after["settings"]["rpm"] == pytest.approx(high, rel=1e-5)
        assert after["commands"] == {"taken": 1, "dropped": 0}

        # A command changes the state.
        socket.send_json({"type": "command", "command": "flush_only", "duration_s": 4})
        flushing = until(socket, status_with(state="FLUSH_ONLY"), seen)
        assert [e["type"] for e in flushing["open_events"]] == ["flush_only"]
        until(
            socket,
            lambda m: m["type"] == "event" and m.get("event", {}).get("type") == "flush_only",
            seen,
        )

        socket.send_json({"type": "speed", "value": "max"})
        done = until(socket, lambda m: m["type"] == "hole_done", seen)
        assert (done["hole_id"], done["end_reason"], done["remaining"]) == (
            "H001",
            "planned_depth",
            1,
        )
        ended = until(socket, lambda m: m["type"] == "status", seen)
        assert (ended["running"], ended["hole_open"]) == (False, False)
        intervals = [m["interval"] for m in seen if m["type"] == "interval"]
        assert intervals[0]["from_md_m"] == 0 and intervals[-1]["to_md_m"] == 1.0
        assert all(set(hello["channels"]) <= set(row) for row in intervals)

        # The next hole starts when asked, and the session ends in the middle of it.
        socket.send_json({"type": "next_hole"})
        hole = until(socket, lambda m: m["type"] == "hole", seen)
        assert hole["hole_id"] == "H002" and len(hole["truth"]["md_m"]) > 10
        until(socket, lambda m: m["type"] == "status" and m["t_s"] >= 2, seen)
        socket.send_json({"type": "finish"})
        finished = until(socket, lambda m: m["type"] == "finished", seen)
    assert not [m for m in seen if m["type"] == "error"]
    assert all("truth" in m for m in seen if m["type"] == "status")

    # The run is in the workspace as a manual run, and its scenario plays it back.
    run_id = finished["run_id"]
    listed = {run["run_id"]: run for run in client.get("/api/runs").json()["runs"]}
    assert listed[run_id]["kind"] == "manual" and listed[run_id]["holes"] == 2
    run_dir = ws.run_dir(run_id)
    cfg = Scenario.model_validate(yaml.safe_load((run_dir / "scenario.yaml").read_text("utf-8")))
    kinds = [command.type for command in cfg.operation.commands]
    assert kinds == ["set", "flush_only", "abort"]
    saved = {p.relative_to(run_dir).as_posix(): p.read_bytes() for p in run_dir.rglob("*.csv")}
    assert saved == csv_bytes(run_scenario(cfg), tmp_path / "again")
    # The session is gone.
    assert client.post(f"/api/sessions/{session_id}/finish").status_code == 404


def test_a_session_without_truth_sends_no_truth(client: TestClient) -> None:
    session_id = open_session(client, bench_raw(1, 1.0))
    seen: list[Message] = []
    with client.websocket_connect(f"/api/sessions/{session_id}/ws") as socket:
        seen.append(socket.receive_json())
        socket.send_json({"type": "speed", "value": "max"})
        socket.send_json({"type": "start"})
        until(socket, lambda m: m["type"] == "hole_done", seen)
        socket.send_json({"type": "finish"})
        until(socket, lambda m: m["type"] == "finished", seen)
    assert {m["type"] for m in seen} >= {"hello", "samples", "interval", "event", "status"}
    assert seen[0].pop("truth") is False  # the switch itself
    text = json.dumps(seen)
    for word in ("truth", "bottom_true", "unit_id", "is_void", "ucs", "soft", "hard"):
        assert word not in text, word


def test_a_stretch_at_speed_20_is_computed_within_its_period() -> None:
    for raw in (bench_raw(1, 3.0), drift_raw(1, 2.0)):
        live = LiveSession("s", Scenario.model_validate(raw), truth=True, name="n")
        live.handle({"type": "speed", "value": 20})
        live.handle({"type": "start"})
        took = []
        for _ in range(40):
            start = time.perf_counter()
            messages = live.tick(TICK_S)
            took.append(time.perf_counter() - start)
            json.dumps(messages)
        assert max(took) < TICK_S, took
        assert live.status()["t_s"] == pytest.approx(80.0)


def test_messages_that_cannot_be_taken_are_answered_with_an_error(client: TestClient) -> None:
    session_id = open_session(client, bench_raw(2, 1.0))
    cases: list[tuple[Message | list[int], str]] = [
        ({"type": "jump"}, "unknown message type"),
        ([1, 2], "an object with a type"),
        ({"type": "speed", "value": 3}, "speed is one of"),
        ({"type": "set"}, "needs one of"),
        ({"type": "set", "percussion_pressure_bar": 100}, "not a setting of method ROTARY"),
        ({"type": "set", "rpm": -5}, "rpm"),
        ({"type": "mode", "mode": "by_feel"}, "mode"),
        ({"type": "mode", "mode": "const_rop"}, "needs a target rate"),
        ({"type": "command", "command": "dance"}, "command is one of"),
        ({"type": "command", "command": "abort", "reason": "bored"}, "reason"),
        ({"type": "next_hole"}, "is not done"),
    ]
    seen: list[Message] = []
    with client.websocket_connect(f"/api/sessions/{session_id}/ws") as socket:
        socket.receive_json()
        for message, words in cases:
            socket.send_json(message)
            error = until(socket, lambda m: m["type"] == "error", seen)
            assert error["code"] == "invalid_request" and words in error["message"], error
        # The session goes on: a mode with its target is taken.
        socket.send_json({"type": "mode", "mode": "const_rop", "rop_m_per_min": 0.5})
        socket.send_json({"type": "start"})
        until(socket, status_with(mode="const_rop"), seen)
        socket.send_json({"type": "command", "command": "abort"})
        done = until(socket, lambda m: m["type"] == "hole_done", seen)
        assert done["end_reason"] == "stopped"
        socket.send_json({"type": "start"})
        error = until(socket, lambda m: m["type"] == "error", seen)
        assert "start the next hole" in error["message"]


def test_a_screen_that_comes_back_gets_the_hole_so_far(client: TestClient) -> None:
    session_id = open_session(client, bench_raw(1, 1.0))
    seen: list[Message] = []
    with client.websocket_connect(f"/api/sessions/{session_id}/ws") as socket:
        socket.receive_json()
        socket.send_json({"type": "speed", "value": 20})
        socket.send_json({"type": "start"})
        until(socket, lambda m: m["type"] == "interval", seen)
    intervals = [m["interval"] for m in seen if m["type"] == "interval"]
    with client.websocket_connect(f"/api/sessions/{session_id}/ws") as socket:
        hello = socket.receive_json()
        assert hello["intervals"][: len(intervals)] == intervals
        assert hello["status"]["running"] is False  # it paused when the screen left
        assert hello["status"]["t_s"] > 0
        assert [e["type"] for e in hello["events"]] == [
            m["event"]["type"] for m in seen if m["type"] == "event" and "event" in m
        ][: len(hello["events"])]
    # Finishing over HTTP writes the run.
    response = client.post(f"/api/sessions/{session_id}/finish")
    assert response.status_code == 200
    run = client.get(f"/api/runs/{response.json()['run_id']}").json()
    assert run["kind"] == "manual"


def test_sessions_are_limited_and_abandoned_ones_are_dropped(client: TestClient) -> None:
    live = client.app.state.sessions  # type: ignore[attr-defined]
    live.limit = 2
    first = open_session(client, bench_raw(1, 1.0))
    open_session(client, bench_raw(1, 1.0))
    body = {"yaml": text_of(bench_raw(1, 1.0))}
    response = client.post("/api/sessions", json=body)
    assert response.status_code == 409 and detail(response)["code"] == "too_many_sessions"
    # A session with a screen is kept; one without is dropped after a while.
    with client.websocket_connect(f"/api/sessions/{first}/ws") as socket:
        socket.receive_json()
        live.idle_s = 0.0
        assert client.post("/api/sessions", json=body).status_code == 201
        assert len(live) == 2
        live.get(first)
    live.sweep()
    assert len(live) == 0


def test_a_session_needs_a_scenario_that_can_be_driven(client: TestClient) -> None:
    quasi = bench_raw(1, 1.0) | {"engine": {"kind": "quasi_static"}}
    response = client.post("/api/sessions", json={"yaml": text_of(quasi)})
    assert response.status_code == 422 and detail(response)["code"] == "invalid_scenario"
    assert "time_domain" in detail(response)["message"]
    response = client.post("/api/sessions", json={"yaml": "name: [unclosed"})
    assert response.status_code == 422 and detail(response)["errors"]
    assert client.post("/api/sessions/nobody/finish").status_code == 404
    with client.websocket_connect("/api/sessions/nobody/ws") as socket:
        error = socket.receive_json()
        assert (error["type"], error["code"]) == ("error", "not_found")
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
        assert closed.value.code == 4404
