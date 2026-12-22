// Manual control: open a session for a scenario, then drive the holes by hand
// (docs/PHASE4.md, design 5). The server computes; this screen sends inputs and draws.

import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { api, type Schemas } from "../api/client";
import { forgetCached } from "../api/resource";
import { formatDuration } from "../format";
import { intervalColumns, type Speed } from "../manual/live";
import { Controls, DepthBar, Gauges, LogList } from "../manual/panels";
import { reportError } from "../state/errors";
import { useLive } from "../state/live";
import { useMeta } from "../state/meta";
import { S } from "../strings";
import type { DrawText } from "../tracks/draw";
import { depthTracks } from "../tracks/model";
import { TrackView } from "../tracks/TrackView";

const M = S.manual;
const DEFAULT_PRESET = "bench_rotary_time";

const TEXT: DrawText = {
  eventLabel: (type) => S.events[type] ?? type,
  axisTitle: S.viewer.depthAxis,
  roleLabel: S.viewer.legend,
  blank: S.viewer.blank,
  withheld: S.viewer.withheld,
};

/** Choose a scenario and open a session for it. */
function Setup() {
  const navigate = useNavigate();
  const [presets, setPresets] = useState<Schemas["PresetInfo"][]>([]);
  const [preset, setPreset] = useState("");
  const [truth, setTruth] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    api
      .presets()
      .then((list) => {
        if (!live) return;
        setPresets(list.presets);
        const names = list.presets.map((item) => item.name);
        setPreset(names.includes(DEFAULT_PRESET) ? DEFAULT_PRESET : (names[0] ?? ""));
      })
      .catch(reportError);
    return () => {
      live = false;
    };
  }, []);

  const open = async () => {
    setBusy(true);
    try {
      const { yaml } = await api.preset(preset);
      const session = await api.openSession(yaml, truth);
      navigate(`/manual/${encodeURIComponent(session.session_id)}`);
    } catch (error) {
      reportError(error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page manual-setup">
      <div className="page-head">
        <h1>{M.title}</h1>
      </div>
      <div className="panel manual-setup-form" data-testid="manual-setup">
        <p className="muted">{M.intro}</p>
        <label className="control-row">
          <span>{M.scenario}</span>
          <select data-testid="manual-preset" value={preset} onChange={(e) => setPreset(e.target.value)}>
            {presets.map((item) => (
              <option key={item.name} value={item.name}>
                {item.source === "workspace" ? `${item.name} (${S.scenario.sourceWorkspace})` : item.name}
              </option>
            ))}
          </select>
        </label>
        <label className="check">
          <input type="checkbox" data-testid="manual-truth" checked={truth} onChange={(e) => setTruth(e.target.checked)} />
          {M.showTruth}
        </label>
        <p className="small muted">{M.truthNote}</p>
        <div>
          <button className="btn btn-primary" data-testid="manual-open" disabled={!preset || busy} onClick={open}>
            {M.open}
          </button>
        </div>
      </div>
    </div>
  );
}

function speedLabel(speed: Speed): string {
  return speed === "max" ? M.speedMax : `${speed}×`;
}

/** A session in progress. */
function Session({ sessionId }: { sessionId: string }) {
  const navigate = useNavigate();
  const meta = useMeta((state) => state.meta);
  const channels = useMeta((state) => state.channels);
  const { link, data, connect, send, leave } = useLive();
  const { hello, status, hole } = data;

  useEffect(() => {
    connect(sessionId);
    return leave;
  }, [sessionId, connect, leave]);

  // The run of a finished session opens in the viewer.
  useEffect(() => {
    if (!data.runId) return;
    forgetCached("/runs");
    navigate(`/runs/${encodeURIComponent(data.runId)}`);
  }, [data.runId, navigate]);

  const length = hole?.length_m ?? 1;
  const set = useMemo(() => {
    if (!meta || data.intervals.length === 0) return null;
    const tracks = depthTracks(
      { interval: { columns: intervalColumns(data.intervals) } },
      { axis: "depth", truth: false, prediction: false, meta, labels: S.viewer.tracks },
    );
    // The whole hole is on the axis from the start: the log grows downwards into it.
    return { ...tracks, extent: [0, length] as const };
  }, [meta, data.intervals, length]);
  const [cursor, setCursor] = useState<number | null>(null);

  if (link === "gone" || link === "taken" || link === "lost") {
    return (
      <div className="page">
        <div className="notice notice-error" role="alert" data-testid="manual-link" data-link={link}>
          <strong>{M.link[link]}</strong>{" "}
          {link !== "gone" && (
            <button className="btn" onClick={() => connect(sessionId)}>
              {M.reconnect}
            </button>
          )}{" "}
          <button className="btn" onClick={() => navigate("/manual")}>
            {M.toSetup}
          </button>
        </div>
      </div>
    );
  }
  if (!meta || !hello || !status || !hole) {
    return (
      <div className="page">
        <p className="muted">{S.common.loading}</p>
      </div>
    );
  }

  const done = !status.hole_open;
  return (
    <div className="manual" data-testid="manual" data-state={status.state} data-running={status.running ? 1 : 0}>
      <div className="toolbar">
        <div className="toolbar-group">
          <strong data-testid="manual-name">{hello.name}</strong>
          <span className="muted">{hello.config_id}</span>
          <span className={`badge ${hello.truth ? "badge-manual" : "badge-imported"}`} data-testid="truth-badge">
            {hello.truth ? M.truthOn : M.truthOff}
          </span>
        </div>
        <div className="toolbar-group">
          <span>
            {S.viewer.hole} <strong data-testid="manual-hole">{status.hole_id}</strong>
          </span>
          <span className="muted">{M.holeOf(status.holes_done + (done ? 0 : 1), status.holes_total)}</span>
          <span className="badge state-badge" data-testid="manual-state">
            {M.states[status.state] ?? status.state}
          </span>
          <span className="mono" data-testid="manual-time">
            {formatDuration(status.t_s)}
          </span>
        </div>
        <div className="toolbar-group">
          <button
            className="btn btn-primary"
            data-testid="run-toggle"
            disabled={done}
            onClick={() => send({ type: status.running ? "pause" : "start" })}
          >
            {status.running ? `⏸ ${M.pause}` : `▶ ${M.start}`}
          </button>
          <div className="segmented" role="group" aria-label={M.speed}>
            {hello.speeds.map((speed) => (
              <button
                key={speed}
                className={`btn${status.speed === speed ? " on" : ""}`}
                data-testid={`speed-${speed}`}
                onClick={() => send({ type: "speed", value: speed })}
              >
                {speedLabel(speed)}
              </button>
            ))}
          </div>
        </div>
        <div className="toolbar-group toolbar-end">
          <button
            className="btn"
            data-testid="next-hole"
            disabled={!done || status.remaining === 0}
            onClick={() => send({ type: "next_hole" })}
          >
            {M.nextHole}
          </button>
          <button className="btn" data-testid="finish" onClick={() => send({ type: "finish" })}>
            {M.finish}
          </button>
        </div>
      </div>

      {data.error && (
        <div className="notice notice-error" role="alert" data-testid="manual-error">
          {data.error}
        </div>
      )}
      {done && (
        <div className="notice notice-ok" data-testid="hole-done">
          {M.holeDone(status.hole_id, M.endReasons[status.end_reason ?? ""] ?? status.end_reason ?? "")}{" "}
          {status.remaining > 0 ? M.holesLeft(status.remaining) : M.noHolesLeft}
        </div>
      )}

      <div className="manual-top">
        <Controls hello={hello} status={status} send={send} />
        <div className="manual-gauges panel">
          <DepthBar hole={hole} status={status} meta={meta} />
          <Gauges hello={hello} latest={data.latest} recent={data.recent} meta={meta} channels={channels} />
        </div>
        <LogList lines={data.lines} open={status.open_events} />
      </div>

      <div className="manual-log panel" data-testid="manual-log" data-rows={data.intervals.length}>
        {set && set.tracks.length > 0 ? (
          <TrackView
            set={set}
            meta={meta}
            text={TEXT}
            cursor={cursor}
            selection={null}
            onCursor={setCursor}
            onPick={() => undefined}
            resetLabel={S.viewer.resetZoom}
          />
        ) : (
          <div className="tracks-empty muted">{M.noIntervals}</div>
        )}
      </div>
    </div>
  );
}

export function Manual() {
  const { sessionId } = useParams();
  return sessionId ? <Session key={sessionId} sessionId={sessionId} /> : <Setup />;
}
