"""Manual control: a session is made over HTTP and driven over a websocket
(docs/PHASE4.md, design 5; docs/PHASE5.md, design 6). Finishing writes the run
(``kind: manual``)."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mwd_sim.api import routes_sites, schemas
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

    yaml: Annotated[
        str | None, Field(max_length=MAX_SCENARIO_BYTES, description="Scenario as YAML")
    ] = None
    site: Annotated[
        str | None, Field(max_length=40, description="Id of a site card, in place of yaml")
    ] = None
    truth: bool = False  # show the rock along the hole and the true hole bottom
    name: Annotated[str | None, Field(max_length=64)] = None  # default: the scenario name

    @model_validator(mode="after")
    def _one_source(self) -> SessionBody:
        if (self.yaml is None) == (self.site is None):
            raise ValueError("give either yaml or site")
        return self


@router.post("/sessions", response_model=schemas.SessionInfo, status_code=201, tags=["sessions"])
def create_session(
    body: SessionBody, ws: Store, live: Annotated[Sessions, Depends(sessions)]
) -> Response:
    """Open a session of manual control for a scenario (time-domain engine, one
    equipment configuration): the scenario of a site card (``site``) or a scenario
    text (``yaml``). Drive it over ``WS /api/sessions/{session_id}/ws``."""
    if body.site is not None:
        card, cfg = routes_sites.card(ws, body.site)
        session = live.create(cfg, body.truth, slug(body.name or cfg.name), card.title, card.speed)
        return fast_json(_info(session), 201)
    assert body.yaml is not None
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
        "title": session.title,
    }


@router.get("/sessions/{session_id}/geology", response_model=schemas.Geology, tags=["sessions"])
def session_geology(session_id: str, live: Annotated[Sessions, Depends(sessions)]) -> Response:
    """The rock grid of a session. Only while its rock view is on (message ``truth``)."""
    return fast_json(live.get(session_id).geology())


@router.get(
    "/sessions/{session_id}/geology/{field}.bin",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
    tags=["sessions"],
)
def session_geology_field(
    session_id: str, field: str, live: Annotated[Sessions, Depends(sessions)]
) -> Response:
    """One field of the rock grid of a session as raw bytes, as
    ``/runs/{run_id}/geology/{field}.bin`` gives it. Only while rock view is on."""
    return Response(
        live.get(session_id).geology_field(field), media_type="application/octet-stream"
    )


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


@router.delete("/sessions/{session_id}", status_code=204, tags=["sessions"])
def drop_session(session_id: str, live: Annotated[Sessions, Depends(sessions)]) -> Response:
    """Throw the session away: nothing is written. (Starting a site again from the
    start does this, so that sessions do not pile up.)"""
    session = live.get(session_id)
    session.discarded = True
    live.remove(session_id)
    return Response(status_code=204)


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
            if session.discarded:  # thrown away over HTTP
                await websocket.close(CLOSE_NOT_FOUND)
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
