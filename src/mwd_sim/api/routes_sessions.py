"""Manual control: a session is made over HTTP and driven over a websocket
(docs/PHASE4.md, design 5). Finishing writes the run (``kind: manual``)."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from mwd_sim.api import schemas
from mwd_sim.api.common import fast_json, workspace, write_new_run
from mwd_sim.api.errors import ApiError
from mwd_sim.api.live import TICK_S, LiveSession, Sessions
from mwd_sim.store import Workspace, slug
from mwd_sim.validation import MAX_SCENARIO_BYTES, check_scenario

router = APIRouter(responses=schemas.ERRORS)
Store = Annotated[Workspace, Depends(workspace)]

# Close codes of the websocket (4000-4999 are for applications).
CLOSE_NOT_FOUND = 4404
CLOSE_TAKEN_OVER = 4409
CLOSE_FINISHED = 4000


def sessions(request: Request) -> Sessions:
    return request.app.state.sessions


class SessionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    yaml: Annotated[str, Field(max_length=MAX_SCENARIO_BYTES, description="Scenario as YAML")]
    truth: bool = False  # show the rock along the hole and the true hole bottom
    name: Annotated[str | None, Field(max_length=64)] = None  # default: the scenario name


@router.post("/sessions", response_model=schemas.SessionInfo, status_code=201, tags=["sessions"])
def create_session(body: SessionBody, live: Annotated[Sessions, Depends(sessions)]) -> Response:
    """Open a session of manual control for a scenario (time-domain engine, one
    equipment configuration). Drive it over ``WS /api/sessions/{session_id}/ws``."""
    check = check_scenario(body.yaml)
    if not check.ok:
        count = len(check.errors)
        raise ApiError(
            422, "invalid_scenario", f"the scenario has {count} problem(s)", check.errors
        )
    assert check.cfg is not None
    session = live.create(check.cfg, body.truth, slug(body.name or check.cfg.name))
    return fast_json(_info(session), 201)


def _info(session: LiveSession) -> dict[str, Any]:
    return {
        "session_id": session.session_id,
        "name": session.name,
        "truth": session.truth,
        "holes": len(session.session.holes),
    }


def _finish(session: LiveSession, ws: Workspace, live: Sessions) -> str:
    """End the session and write its run. Runs once; later calls give the same id."""
    with session.finishing:
        if session.run_id is None:
            result = session.finish()
            session.run_id = write_new_run(ws, session.name, result, kind="manual")
            live.remove(session.session_id)
        return session.run_id


@router.post("/sessions/{session_id}/finish", response_model=schemas.SessionDone, tags=["sessions"])
def finish_session(
    session_id: str, ws: Store, live: Annotated[Sessions, Depends(sessions)]
) -> Response:
    """End the session: the hole in progress is aborted, the run is written into the
    workspace with ``kind: manual`` and its ``scenario.yaml`` plays the session back."""
    return fast_json({"run_id": _finish(live.get(session_id), ws, live)})


@router.websocket("/sessions/{session_id}/ws")
async def session_socket(websocket: WebSocket, session_id: str) -> None:
    """The messages of design 5. Every 0.1 s the server moves the hole by
    ``speed × 0.1 s`` and sends what came out."""
    app = websocket.app
    live: Sessions = app.state.sessions
    ws: Workspace = app.state.workspace
    await websocket.accept()
    try:
        session = live.get(session_id)
    except ApiError as error:
        await websocket.send_json({"type": "error", "code": error.code, "message": error.message})
        await websocket.close(CLOSE_NOT_FOUND)
        return

    session.connection += 1
    mine = session.connection
    session.connected = True
    loop = asyncio.get_running_loop()
    receiver: asyncio.Task[Any] | None = None

    async def send(messages: list[dict[str, Any]]) -> None:
        for message in messages:
            await websocket.send_text(fast_json(message).body.decode("utf-8"))

    try:
        await send([await asyncio.to_thread(_hello, session)])
        receiver = asyncio.create_task(websocket.receive_json())
        next_tick = loop.time() + TICK_S
        while True:
            if session.connection != mine:  # another screen took the session over
                await websocket.close(CLOSE_TAKEN_OVER)
                return
            if session.run_id is not None:  # finished over HTTP
                await send([{"type": "finished", "run_id": session.run_id}])
                await websocket.close(CLOSE_FINISHED)
                return
            await asyncio.wait({receiver}, timeout=max(0.0, next_tick - loop.time()))
            if receiver.done():
                message = receiver.result()  # raises when the screen went away
                receiver = asyncio.create_task(websocket.receive_json())
                if isinstance(message, dict) and message.get("type") == "finish":
                    run_id = await asyncio.to_thread(_finish, session, ws, live)
                    await send([{"type": "finished", "run_id": run_id}])
                    await websocket.close(CLOSE_FINISHED)
                    return
                await send(await asyncio.to_thread(session.handle, message))
            if loop.time() >= next_tick:
                await send(await asyncio.to_thread(session.tick, TICK_S))
                # A slow stretch is not made up for: the next one starts a period from now.
                next_tick = max(next_tick + TICK_S, loop.time())
    except (WebSocketDisconnect, RuntimeError, ValueError):
        pass  # the screen went away, or sent something that is not JSON
    finally:
        if receiver is not None:
            receiver.cancel()
            with contextlib.suppress(BaseException):
                await receiver
        if session.connection == mine:
            live.left(session)


def _hello(session: LiveSession) -> dict[str, Any]:
    with session.lock:
        return session.hello()
