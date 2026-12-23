// The viewer of one run: the log tracks of a hole, the detail of an interval and
// playback of the crosshair. The switch "truth" decides whether truth data are asked
// for at all: when it is off, no request carries truth=1.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import type { RunSummary, Schemas } from "../api/client";
import { useResource } from "../api/resource";
import { IntervalDetail } from "../components/IntervalDetail";
import { formatNumber } from "../format";
import { useMeta } from "../state/meta";
import { ScenePanel } from "../scene/ScenePanel";
import { useSession } from "../state/session";
import { SPEEDS, useViewer } from "../state/viewer";
import { S } from "../strings";
import { findInterval, nearest, numbers } from "../tracks/data";
import type { DrawText } from "../tracks/draw";
import { depthTracks, type HoleTables, segmentAt, timeTracks } from "../tracks/model";
import {
  duration,
  mdAt,
  type Path,
  pathFromIntervals,
  pathFromSamples,
  timeAt,
} from "../tracks/playback";
import { TrackView } from "../tracks/TrackView";

type HoleTable = Schemas["HoleTable"];
type SampleTable = Schemas["SampleTable"];
type Detail = Schemas["IntervalDetail"];
type Paths = Schemas["Paths"];
type Geology = Schemas["Geology"];

const TEXT: DrawText = {
  eventLabel: (type) => S.events[type] ?? type,
  axisTitle: "",
  roleLabel: S.viewer.legend,
  blank: S.viewer.blank,
  withheld: S.viewer.withheld,
};

function Legend({ truth, prediction, time }: { truth: boolean; prediction: boolean; time: boolean }) {
  const colors = useMeta((state) => state.meta?.tracks.colors);
  if (!colors) return null;
  const l = S.viewer.legend;
  const item = (label: string, color: string, dashed = false) => (
    <span className="legend-item" key={label}>
      <svg width="22" height="8" aria-hidden="true">
        <line
          x1="1"
          y1="4"
          x2="21"
          y2="4"
          stroke={color}
          strokeWidth="2"
          strokeDasharray={dashed ? "5 3" : undefined}
        />
      </svg>
      {label}
    </span>
  );
  return (
    <span className="legend" data-testid="legend">
      {item(l.measured, colors.measured)}
      {time && item(l.command, colors.command, true)}
      {time && item(l.bottom, colors.bottom)}
      {truth && item(l.truth, colors.truth)}
      {prediction && item(l.prediction, colors.categorical[2]!)}
    </span>
  );
}

export function Viewer() {
  const { runId = "" } = useParams();
  const [search, setSearch] = useSearchParams();
  const meta = useMeta((state) => state.meta);
  const channels = useMeta((state) => state.channels);
  const setLastRun = useSession((state) => state.setLastRun);
  const viewer = useViewer();
  const base = `/runs/${encodeURIComponent(runId)}`;

  const run = useResource<RunSummary>(base).data;
  useEffect(() => {
    if (run) setLastRun(runId);
  }, [run, runId, setLastRun]);

  const holeIds = useMemo(() => (run?.holes.hole_id ?? []).map(String), [run]);
  const asked = search.get("hole");
  const holeId = asked && holeIds.includes(asked) ? asked : (holeIds[0] ?? null);
  const hasTime = !!run?.has_time_log;
  const axis = hasTime ? viewer.axis : "depth";
  const truth = viewer.truth && !!run?.has_truth;
  const prediction = viewer.prediction && !!run?.has_prediction;

  const holeBase = run && holeId ? `${base}/holes/${encodeURIComponent(holeId)}` : null;
  const interval = useResource<HoleTable>(holeBase && `${holeBase}/interval`, { truth });
  const events = useResource<HoleTable>(holeBase && `${holeBase}/events`, { truth });
  const sample = useResource<SampleTable>(axis === "time" && holeBase ? `${holeBase}/sample` : null, {
    truth,
  });
  const predicted = useResource<HoleTable>(prediction && holeBase ? `${holeBase}/prediction` : null);

  // The 3D view: hole paths of the measured data, and the rock grid only with truth on.
  const scene = viewer.scene;
  const pathChannels = run?.channels ?? [];
  const pathChannel = pathChannels.includes(viewer.pathChannel)
    ? viewer.pathChannel
    : (pathChannels[0] ?? null);
  const paths = useResource<Paths>(scene && run ? `${base}/paths` : null, { channel: pathChannel });
  const geology = useResource<Geology>(
    scene && truth && run?.has_geology ? `${base}/geology` : null,
    { truth: true },
  );
  const rockSource = useMemo(
    () =>
      truth && geology.data?.has_truth
        ? {
            info: geology.data,
            fieldPath: (name: string) => `${base}/geology/${name}.bin`,
            params: { truth: true },
          }
        : null,
    [truth, geology.data, base],
  );

  const [cursor, setCursor] = useState<number | null>(null);
  const [picked, setPicked] = useState<number | null>(null); // row of the depth log
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    setCursor(null);
    setPlaying(false);
  }, [runId, holeId, axis]);
  useEffect(() => setPicked(null), [runId, holeId]);

  // Depth of the bit against time, for playing along the depth axis as well.
  const depthPath = useResource<SampleTable>(
    playing && axis === "depth" && hasTime && holeBase ? `${holeBase}/sample` : null,
    { columns: "md_m" },
  );

  const tables: HoleTables | null = useMemo(() => {
    if (!interval.data) return null;
    return {
      interval: interval.data,
      events: events.data,
      sample: sample.data,
      prediction: predicted.data,
    };
  }, [interval.data, events.data, sample.data, predicted.data]);

  const set = useMemo(() => {
    if (!meta || !tables) return null;
    const options = { axis, truth, prediction, meta, labels: S.viewer.tracks };
    if (axis === "time") return tables.sample ? timeTracks(tables, options) : null;
    return depthTracks(tables, options);
  }, [meta, tables, axis, truth, prediction]);

  const from = useMemo(() => numbers(interval.data?.columns.from_md_m), [interval.data]);
  const to = useMemo(() => numbers(interval.data?.columns.to_md_m), [interval.data]);

  const path: Path | null = useMemo(() => {
    if (axis === "time") return sample.data ? pathFromSamples(sample.data.columns) : null;
    if (hasTime) return depthPath.data ? pathFromSamples(depthPath.data.columns) : null;
    return interval.data ? pathFromIntervals(interval.data.columns) : null;
  }, [axis, hasTime, sample.data, depthPath.data, interval.data]);

  // Bit depth at the crosshair (the 3D view follows it).
  const cursorMd = useMemo(() => {
    if (cursor == null) return null;
    if (axis === "depth") return cursor;
    const columns = sample.data?.columns;
    if (!columns) return null;
    const t = numbers(columns.t_s);
    const row = nearest(t, cursor);
    const md = row < 0 ? null : columns.md_m?.[row];
    return typeof md === "number" ? md : null;
  }, [cursor, axis, sample.data]);

  const pick = useCallback(
    (position: number) => {
      let md: number | null = position;
      if (axis === "time") {
        const columns = sample.data?.columns;
        const row = columns ? nearest(numbers(columns.t_s), position) : -1;
        const value = row < 0 ? null : columns?.md_m?.[row];
        md = typeof value === "number" ? value : null;
      }
      const row = md == null ? -1 : findInterval(from, to, md);
      setPicked(row >= 0 ? row : null);
    },
    [axis, sample.data, from, to],
  );

  const detail = useResource<Detail>(picked != null && holeBase ? `${holeBase}/detail` : null, {
    index: picked ?? 0,
    truth,
  });
  const lastDetail = useRef<Detail | null>(null);
  if (detail.data) lastDetail.current = detail.data;
  if (picked == null) lastDetail.current = null;

  const selection: [number, number] | null = useMemo(() => {
    if (picked == null || picked >= from.length) return null;
    if (axis === "depth") return [from[picked]!, to[picked]!];
    if (!path) return null;
    return [timeAt(path, from[picked]!), timeAt(path, to[picked]!)];
  }, [picked, from, to, axis, path]);

  // Playback: the crosshair follows the time of the hole (or the depth log alone).
  const clock = useRef(0);
  const cursorRef = useRef(cursor);
  cursorRef.current = cursor;
  useEffect(() => {
    if (!playing || !path) return;
    const [start, end] = duration(path);
    const now = cursorRef.current;
    clock.current = now == null ? start : axis === "time" ? now : timeAt(path, now);
    if (clock.current >= end - 1e-9) clock.current = start;
    let last = performance.now();
    let frame = 0;
    const step = (time: number) => {
      const elapsed = Math.min(0.25, (time - last) / 1000);
      last = time;
      clock.current = Math.min(end, clock.current + elapsed * viewer.speed);
      setCursor(axis === "time" ? clock.current : mdAt(path, clock.current));
      if (clock.current >= end) setPlaying(false);
      else frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [playing, path, axis, viewer.speed]);

  const text = useMemo(
    () => ({ ...TEXT, axisTitle: axis === "depth" ? S.viewer.depthAxis : S.viewer.timeAxis }),
    [axis],
  );

  if (!run || !meta) return <div className="page muted">{S.common.loading}</div>;
  const v = S.viewer;
  const holeIndex = holeId ? holeIds.indexOf(holeId) : -1;
  const goHole = (id: string) => {
    const next = new URLSearchParams(search);
    next.set("hole", id);
    setSearch(next, { replace: true });
  };

  const readout: string[] = [];
  if (cursor != null && set) {
    readout.push(
      axis === "depth" ? `${formatNumber(cursor, 4)} m` : `${formatNumber(cursor, 5)} s`,
    );
    if (axis === "time" && cursorMd != null) readout.push(`${formatNumber(cursorMd, 4)} m`);
    for (const track of set.tracks) {
      if (track.type !== "band") continue;
      for (const lane of track.lanes) {
        const segment = segmentAt(lane.segments, cursor);
        if (segment) readout.push(`${track.title}${lane.label ? `·${lane.label}` : ""} ${segment.name}`);
      }
    }
  }
  const loading = interval.loading || (axis === "time" && sample.loading);

  return (
    <div className="viewer" data-testid="viewer">
      <div className="toolbar">
        <div className="toolbar-group">
          <strong data-testid="viewer-run-name">{run.name}</strong>
          <span className="muted">
            {S.runs.engine[run.engine ?? ""] ?? S.runs.kind[run.kind] ?? run.kind}
          </span>
        </div>
        <div className="toolbar-group">
          <label htmlFor="hole-select">{v.hole}</label>
          <button
            className="btn btn-icon"
            aria-label="previous hole"
            disabled={holeIndex <= 0}
            onClick={() => goHole(holeIds[holeIndex - 1]!)}
          >
            ‹
          </button>
          <select
            id="hole-select"
            data-testid="hole-select"
            value={holeId ?? ""}
            onChange={(event) => goHole(event.target.value)}
          >
            {holeIds.map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
          <button
            className="btn btn-icon"
            aria-label="next hole"
            disabled={holeIndex < 0 || holeIndex >= holeIds.length - 1}
            onClick={() => goHole(holeIds[holeIndex + 1]!)}
          >
            ›
          </button>
          <span className="muted small">{v.holes(holeIds.length)}</span>
        </div>
        <div className="toolbar-group" role="group" aria-label={v.axis}>
          <span>{v.axis}</span>
          <span className="segmented">
            <button
              className={axis === "depth" ? "btn on" : "btn"}
              data-testid="axis-depth"
              onClick={() => viewer.set({ axis: "depth" })}
            >
              {v.axisDepth}
            </button>
            <button
              className={axis === "time" ? "btn on" : "btn"}
              data-testid="axis-time"
              disabled={!hasTime}
              title={hasTime ? "" : v.noTimeLog}
              onClick={() => viewer.set({ axis: "time" })}
            >
              {v.axisTime}
            </button>
          </span>
        </div>
        <div className="toolbar-group">
          <label className="check" title={run.has_truth ? "" : v.noTruth}>
            <input
              type="checkbox"
              data-testid="truth-switch"
              checked={truth}
              disabled={!run.has_truth}
              onChange={(event) => viewer.set({ truth: event.target.checked })}
            />
            {v.truth}
          </label>
          <label className="check">
            <input
              type="checkbox"
              data-testid="scene-switch"
              checked={scene}
              onChange={(event) => viewer.set({ scene: event.target.checked })}
            />
            {S.scene.show}
          </label>
          <label className="check" title={run.has_prediction ? "" : v.noPrediction}>
            <input
              type="checkbox"
              data-testid="prediction-switch"
              checked={prediction}
              disabled={!run.has_prediction}
              onChange={(event) => viewer.set({ prediction: event.target.checked })}
            />
            {v.prediction}
          </label>
        </div>
        <div className="toolbar-group">
          {run.has_time_log ? (
            <Link
              className="btn"
              data-testid="to-replay"
              to={`/replay/${encodeURIComponent(run.run_id)}${holeId ? `?hole=${encodeURIComponent(holeId)}` : ""}`}
            >
              {v.toReplay}
            </Link>
          ) : (
            <span className="btn disabled" aria-disabled="true" title={S.review.noReplay} data-testid="to-replay">
              {v.toReplay}
            </span>
          )}
        </div>
        <div className="toolbar-group">
          <button
            className={playing ? "btn on" : "btn"}
            data-testid="play"
            disabled={!set}
            onClick={() => setPlaying((value) => !value)}
          >
            {playing ? `❚❚ ${v.pause}` : `▶ ${v.play}`}
          </button>
          <select
            aria-label={v.speed}
            data-testid="speed"
            value={viewer.speed}
            onChange={(event) => viewer.set({ speed: Number(event.target.value) })}
          >
            {SPEEDS.map((speed) => (
              <option key={speed} value={speed}>
                ×{speed}
              </option>
            ))}
          </select>
        </div>
        <Legend truth={truth} prediction={prediction} time={axis === "time"} />
      </div>

      <div className="viewer-body">
        {scene && (
          <div className="viewer-scene panel">
            <ScenePanel
              meta={meta}
              rock={rockSource}
              rockNote={!run.has_geology ? S.scene.noRock : !truth ? S.scene.rockHidden : undefined}
              paths={paths.data}
              channels={pathChannels}
              channel={pathChannel}
              onChannel={(name) => viewer.set({ pathChannel: name })}
              selected={holeId}
              bitMd={cursorMd}
              onPick={goHole}
            />
          </div>
        )}
        <div className="viewer-tracks panel">
          {set && set.tracks.length > 0 ? (
            <TrackView
              set={set}
              meta={meta}
              text={text}
              cursor={cursor}
              selection={selection}
              onCursor={(position) => {
                if (!playing) setCursor(position);
              }}
              onPick={pick}
              resetLabel={v.resetZoom}
            />
          ) : (
            <div className="tracks-empty muted">{loading ? S.common.loading : v.emptyHole}</div>
          )}
          <div className="track-status">
            <span data-testid="cursor-readout" data-playing={playing ? "1" : "0"}>
              {readout.length > 0 ? `${v.cursor} ${readout.join(" · ")}` : v.hint}
            </span>
            {!run.has_truth && <span className="muted">{v.noTruth}</span>}
          </div>
        </div>
      </div>

      <div className={picked == null ? "viewer-detail panel compact" : "viewer-detail panel"}>
        <IntervalDetail
          detail={picked == null ? null : (detail.data ?? lastDetail.current)}
          meta={meta}
          channels={channels}
        />
      </div>
      {holeIds.length === 0 && (
        <div className="notice">
          {v.emptyHole} <Link to="/runs">{S.common.toRuns}</Link>
        </div>
      )}
    </div>
  );
}
