// The drilling screen (docs/PHASE5.md, design 3): the operator's seat of a session.
// The server computes; this screen connects to the session, sends inputs and draws.

import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import type { Schemas } from "../api/client";
import { forgetCached, useBytes, useResource } from "../api/resource";
import { Commands, Settings } from "../drill/Controls";
import { EventList } from "../drill/EventList";
import { Gauges } from "../drill/Gauges";
import { HoleMap } from "../drill/HoleMap";
import { LiveLog } from "../drill/LiveLog";
import type { Reading } from "../drill/motion";
import { ROCK_VIEWS, type RockGrid, type RockView } from "../drill/rock";
import { warningsOf } from "../drill/warning";
import { formatDuration } from "../format";
import type { Speed } from "../manual/live";
import { type CameraName, CAMERAS } from "../rig/camera";
import { hexToRgb, slotColor } from "../scene/colors";
import { fieldArray, gridOf } from "../scene/grid";
import { useLive } from "../state/live";
import { useMeta } from "../state/meta";
import { useSession } from "../state/session";
import { S } from "../strings";

const DrillScene = lazy(() => import("../drill/DrillScene"));

const T = S.drill;
export const NEXT_HOLE_S = 3; // a hole that is over waits this long before the next

function speedLabel(speed: Speed): string {
  return speed === "max" ? T.speedMax : `${speed}×`;
}

export function Drill() {
  const { sessionId = "" } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const meta = useMeta((state) => state.meta);
  const { link, data, connect, send, leave } = useLive();
  const setDrill = useSession((state) => state.setDrill);
  const setReview = useSession((state) => state.setReview);
  const drive = useSession((state) => state.drillOptions[sessionId]?.drive ?? "auto");
  const { hello, status, hole } = data;
  const startNow = (location.state as { start?: boolean } | null)?.start === true;
  const [camera, setCamera] = useState<CameraName>("section");
  const [follow, setFollow] = useState(false);
  const [autoNext, setAutoNext] = useState(drive === "auto");
  const [countdown, setCountdown] = useState<number | null>(null);
  // Rock view. The server sends the rock only while it is on (`data.truth`); what is
  // shown of it ("drilled" or "all") is a choice of this screen.
  const [shown, setShown] = useState<"drilled" | "all">("drilled");
  const rockView: RockView = data.truth ? shown : "hidden";
  const chooseRock = (view: RockView) => {
    if (view !== "hidden") setShown(view);
    if ((view !== "hidden") !== data.truth) send({ type: "truth", on: view !== "hidden" });
  };
  const rockPath = `/sessions/${sessionId}/geology`;
  const geology = useResource<Schemas["Geology"]>(data.truth ? rockPath : null);
  const fields = geology.data?.fields ?? [];
  const unitField = fields.find((field) => field.name === "unit_id");
  const hasVoids = fields.some((field) => field.name === "is_void" && (field.max ?? 0) > 0);
  const unitBytes = useBytes(data.truth && unitField ? `${rockPath}/unit_id.bin` : null);
  const voidBytes = useBytes(data.truth && hasVoids ? `${rockPath}/is_void.bin` : null);
  const rock = useMemo<RockGrid | null>(() => {
    const grid = gridOf(geology.data);
    if (!grid || !unitField || !unitBytes.data || (hasVoids && !voidBytes.data)) return null;
    return {
      grid,
      units: fieldArray(unitBytes.data, unitField.dtype),
      voids: voidBytes.data ? fieldArray(voidBytes.data, "uint8") : null,
    };
  }, [geology.data, unitField, unitBytes.data, hasVoids, voidBytes.data]);
  // Rock view off: the screen drops what it holds of the rock.
  const truthOn = data.truth;
  useEffect(() => {
    if (!truthOn) forgetCached(rockPath);
  }, [truthOn, rockPath]);
  const palette = meta?.tracks.colors;
  const rockColors = useMemo(
    () => ({ unit: slotColor(palette?.categorical ?? ["#888888"]), open: hexToRgb(palette?.void ?? "#888888") }),
    [palette],
  );

  useEffect(() => {
    connect(sessionId);
    setDrill(sessionId);
    return leave;
  }, [sessionId, connect, leave, setDrill]);
  useEffect(() => setAutoNext(drive === "auto"), [drive]);

  // Opened from the site screen: the hole starts at once (design 2). The mark is
  // taken off the history entry, so that a reload does not start a paused hole.
  const ready = hello !== null && link === "open";
  useEffect(() => {
    if (!ready || !startNow) return;
    if (drive === "manual") send({ type: "speed", value: 1 }); // at the pace of an operator
    send({ type: "start" });
    navigate(location.pathname, { replace: true, state: null });
  }, [ready, startNow, drive, send, navigate, location.pathname]);

  // A session that is over is no longer "in progress".
  useEffect(() => {
    if (link === "gone" || link === "finished") setDrill(null);
  }, [link, setDrill]);

  // The record of a finished session opens in the result screen.
  useEffect(() => {
    if (!data.runId) return;
    forgetCached("/runs");
    setDrill(null);
    setReview(data.runId);
    navigate(`/review/${encodeURIComponent(data.runId)}`);
  }, [data.runId, navigate, setDrill, setReview]);

  // How deep every hole went, as far as this screen has seen it. A hole before the
  // one in progress that it has not seen (after a reload) is taken at its planned length.
  const [seen, setSeen] = useState<Record<string, number>>({});
  useEffect(() => setSeen({}), [sessionId]);
  const holeId = status?.hole_id;
  const bottom = status?.bottom_m;
  useEffect(() => {
    if (holeId === undefined || bottom === undefined) return;
    setSeen((last) => (last[holeId] === bottom ? last : { ...last, [holeId]: bottom }));
  }, [holeId, bottom]);
  const ends = useMemo(() => {
    if (!hello || !status) return {};
    const made: Record<string, number> = {};
    const now = hello.holes.findIndex((item) => item.hole_id === status.hole_id);
    hello.holes.forEach((item, k) => {
      if (k < now) made[item.hole_id] = seen[item.hole_id] ?? item.length_m;
    });
    if (!status.hole_open) made[status.hole_id] = status.bottom_m;
    return made;
  }, [hello, status, seen]);

  // A hole that is over: the next one starts by itself after a moment (it can be
  // switched off), and after the last one the record is saved.
  const over = status !== null && !status.hole_open;
  const overKey = over ? `${status.hole_id}:${status.remaining}` : "";
  useEffect(() => {
    if (!overKey || !autoNext) {
      setCountdown(null);
      return;
    }
    setCountdown(NEXT_HOLE_S);
    const timer = window.setInterval(() => setCountdown((left) => (left === null ? null : left - 1)), 1000);
    return () => window.clearInterval(timer);
  }, [overKey, autoNext]);
  const remaining = status?.remaining ?? 0;
  useEffect(() => {
    if (countdown === null || countdown > 0) return;
    setCountdown(null);
    if (remaining > 0) {
      send({ type: "next_hole" });
      send({ type: "start" });
    } else {
      send({ type: "finish" });
    }
  }, [countdown, remaining, send]);

  const reading = useMemo<Reading | null>(
    // A hole that is over, however it ended, is drawn as ended: the rods are out.
    () =>
      status && {
        hole: status.hole_id,
        md_m: status.md_m,
        t_s: status.t_s,
        state: status.hole_open ? status.state : "END",
        rods: status.rod_count ?? null,
      },
    [status],
  );

  if (link === "gone" || link === "taken" || link === "lost") {
    return (
      <div className="console console-page">
        <div className="console-notice" role="alert" data-testid="drill-link" data-link={link}>
          <strong>{T.link[link]}</strong>
          {link !== "gone" && (
            <button className="cbtn" onClick={() => connect(sessionId)}>
              {T.reconnect}
            </button>
          )}
          <Link to="/">{T.toSites}</Link>
        </div>
      </div>
    );
  }
  if (!meta || !hello || !status || !hole || !reading) {
    return (
      <div className="console console-page">
        <p className="console-wait">{link === "finished" ? T.saving : T.connecting}</p>
      </div>
    );
  }

  const state = over ? "END" : status.running ? status.state : null;
  // The warning lamp: a state or an open event that the server names as a warning.
  const warnings = warningsOf(hello, status.state, status.open_events).map((code) => T.states[code] ?? S.events[code] ?? code);
  const index = hello.site.holes.findIndex((item) => item.hole_id === status.hole_id);
  const next = () => {
    send({ type: "next_hole" });
    send({ type: "start" });
  };
  return (
    <div
      className="console console-page"
      data-testid="drill"
      data-state={status.state}
      data-running={status.running}
      data-hole={status.hole_id}
      data-hole-open={status.hole_open}
      data-drive={drive}
    >
      <header className="console-head">
        <h1 className="console-title" data-testid="drill-title">
          {hello.title ?? hello.name}
        </h1>
        <span className="console-hole" data-testid="drill-hole">
          {T.holeOf(hole.index + 1, status.holes_total, status.hole_id)}
        </span>
        <span className={status.running ? "lamp lamp-on" : "lamp"} data-testid="drill-state">
          {state ? (T.states[state] ?? state) : T.paused}
        </span>
        <span className="console-clock" data-testid="drill-clock" title={T.clock}>
          {formatDuration(status.t_s)}
        </span>
        <span className="console-rods" data-testid="drill-rods">
          {hello.rig.rod_length_m != null ? T.rods(status.rod_count) : ""}
        </span>
        <span
          className={warnings.length > 0 ? "lamp lamp-warning lamp-on" : "lamp lamp-warning"}
          role="status"
          data-testid="drill-warning"
          data-on={warnings.length > 0}
        >
          {warnings.length > 0 ? `${T.warning} · ${warnings.join(", ")}` : T.warningOff}
        </span>
        <span className="console-rock" title={T.rockNote}>
          <span className="console-label">{T.rock}</span>
          <span className="segmented" role="radiogroup" aria-label={T.rock}>
            {ROCK_VIEWS.map((view) => (
              <button
                key={view}
                type="button"
                role="radio"
                aria-checked={rockView === view}
                className={rockView === view ? "segment on" : "segment"}
                data-testid={`rock-${view}`}
                onClick={() => chooseRock(view)}
              >
                {T.rockViews[view]}
              </button>
            ))}
          </span>
        </span>
        <button className="cbtn console-end" data-testid="drill-end" title={T.endNote} onClick={() => send({ type: "finish" })}>
          {T.end}
        </button>
      </header>

      <div className="console-body">
        <aside className="console-side">
          <HoleMap site={hello.site} current={status.hole_id} ends={ends} />
          <EventList lines={data.lines} open={status.open_events} />
        </aside>
        <section className="console-scene" aria-label={T.scene}>
          <Suspense fallback={null}>
            {index >= 0 && (
              <DrillScene
                site={hello.site}
                rig={hello.rig}
                index={index}
                reading={reading}
                bottom_m={status.bottom_m}
                ends={ends}
                running={status.running}
                camera={camera}
                follow={follow}
                warningStates={hello.warning_states}
                rockView={rockView}
                rock={rock}
                rockColors={rockColors}
              />
            )}
          </Suspense>
          <div className="scene-tools">
            <div className="segmented" role="radiogroup" aria-label={T.camera}>
              {CAMERAS.map((name) => (
                <button
                  key={name}
                  type="button"
                  role="radio"
                  aria-checked={camera === name}
                  className={camera === name ? "segment on" : "segment"}
                  data-testid={`camera-${name}`}
                  onClick={() => setCamera(name)}
                >
                  {T.cameras[name]}
                </button>
              ))}
            </div>
            <label className="scene-check">
              <input type="checkbox" checked={follow} data-testid="follow" onChange={(event) => setFollow(event.target.checked)} />
              {T.follow}
            </label>
          </div>
          {rockView !== "hidden" && geology.data?.unit_names && palette && (
            <div className="rock-legend" data-testid="rock-legend">
              <strong>{T.rockLegend}</strong>
              {geology.data.unit_names.map((name, id) => (
                <span key={name} className="rock-key">
                  <i style={{ background: palette.categorical[id % palette.categorical.length] }} />
                  {name}
                </span>
              ))}
              {hasVoids && (
                <span className="rock-key">
                  <i style={{ background: palette.void }} />
                  {T.openSpace}
                </span>
              )}
            </div>
          )}
          {data.error && (
            <div className="scene-error" role="alert" data-testid="drill-error">
              {data.error}
            </div>
          )}
          {over && (
            <div className="scene-note" role="status" data-testid="hole-over">
              <strong>{T.holeDone(status.hole_id, T.endReasons[status.end_reason ?? ""] ?? status.end_reason ?? "")}</strong>
              <span>{remaining > 0 ? (countdown !== null ? T.nextIn(Math.max(countdown, 0)) : "") : T.allDone}</span>
            </div>
          )}
        </section>
        <LiveLog
          key={status.hole_id}
          meta={meta}
          hello={hello}
          hole={hole}
          intervals={data.intervals}
          rockUpTo_m={rockView === "hidden" ? undefined : rockView === "drilled" ? status.bottom_m : null}
        />
      </div>
      <footer className="console-foot">
        <div className="foot-run">
          <div className="depth-readout">
            <span className="depth-label">{T.depth}</span>
            <span className="depth-value" data-testid="drill-depth">
              {status.bottom_m.toFixed(2)}
            </span>
            <span className="depth-unit">m</span>
            {status.truth && (
              <span className="depth-true" data-testid="true-bottom">
                {T.trueBottom(status.truth.bottom_true_m.toFixed(2))}
              </span>
            )}
          </div>
          <div className="console-buttons">
            {over ? (
              remaining > 0 ? (
                <button className="cbtn cbtn-main" data-testid="drill-next" onClick={next}>
                  {T.nextHole}
                </button>
              ) : (
                <button className="cbtn cbtn-main" data-testid="drill-finish" onClick={() => send({ type: "finish" })}>
                  {T.finish}
                </button>
              )
            ) : status.running ? (
              <button className="cbtn cbtn-main" data-testid="drill-pause" onClick={() => send({ type: "pause" })}>
                {T.pause}
              </button>
            ) : (
              <button className="cbtn cbtn-main" data-testid="drill-start" onClick={() => send({ type: "start" })}>
                {T.start}
              </button>
            )}
            <div className="segmented" role="radiogroup" aria-label={T.speed}>
              {hello.speeds.map((speed) => (
                <button
                  key={String(speed)}
                  type="button"
                  role="radio"
                  aria-checked={status.speed === speed}
                  className={status.speed === speed ? "segment on" : "segment"}
                  data-testid={`drill-speed-${speed}`}
                  onClick={() => send({ type: "speed", value: speed })}
                >
                  {speedLabel(speed)}
                </button>
              ))}
            </div>
          </div>
          <label className="scene-check">
            <input type="checkbox" checked={autoNext} data-testid="auto-next" onChange={(event) => setAutoNext(event.target.checked)} />
            {T.autoNext}
          </label>
        </div>
        <Gauges gauges={hello.gauges} latest={data.latest} />
        <div className="foot-controls">
          <Commands status={status} send={send} />
          <Settings hello={hello} status={status} lines={data.lines} send={send} />
        </div>
      </footer>
    </div>
  );
}
