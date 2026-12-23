// The drilling screen (docs/PHASE5.md, design 3): the operator's seat of a session.
// The server computes; this screen connects to the session, sends inputs and draws.

import { useEffect } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import { forgetCached } from "../api/resource";
import { formatDuration } from "../format";
import type { Speed } from "../manual/live";
import { useLive } from "../state/live";
import { useSession } from "../state/session";
import { S } from "../strings";

const T = S.drill;

function speedLabel(speed: Speed): string {
  return speed === "max" ? T.speedMax : `${speed}×`;
}

export function Drill() {
  const { sessionId = "" } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const { link, data, connect, send, leave } = useLive();
  const setDrill = useSession((state) => state.setDrill);
  const setReview = useSession((state) => state.setReview);
  const drive = useSession((state) => state.drillOptions[sessionId]?.drive ?? "auto");
  const { hello, status, hole } = data;
  const startNow = (location.state as { start?: boolean } | null)?.start === true;

  useEffect(() => {
    connect(sessionId);
    setDrill(sessionId);
    return leave;
  }, [sessionId, connect, leave, setDrill]);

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
  if (!hello || !status || !hole) {
    return (
      <div className="console console-page">
        <p className="console-wait">{T.connecting}</p>
      </div>
    );
  }

  const state = status.running || !status.hole_open ? status.state : null;
  return (
    <div
      className="console console-page"
      data-testid="drill"
      data-state={status.state}
      data-running={status.running}
      data-hole={status.hole_id}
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
      </header>
      <div className="console-body">
        <section className="console-scene" aria-label={T.scene} />
        <section className="console-log" aria-label={T.log} />
      </div>
      <footer className="console-foot">
        <div className="depth-readout">
          <span className="depth-label">{T.depth}</span>
          <span className="depth-value" data-testid="drill-depth">
            {status.bottom_m.toFixed(2)}
          </span>
          <span className="depth-unit">m</span>
        </div>
        <div className="console-buttons">
          {status.running ? (
            <button className="cbtn cbtn-main" data-testid="drill-pause" onClick={() => send({ type: "pause" })}>
              {T.pause}
            </button>
          ) : (
            <button
              className="cbtn cbtn-main"
              data-testid="drill-start"
              disabled={!status.hole_open}
              onClick={() => send({ type: "start" })}
            >
              {T.start}
            </button>
          )}
          <span className="console-label">{T.speed}</span>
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
      </footer>
    </div>
  );
}
