// Replay (docs/PHASE5.md, design 9): the cockpit screen moved by a saved time log.
// Nothing is computed: at every moment the record is looked up and drawn. The
// controls are off; what the operator did is shown as it was recorded.

import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import type { RunSummary, Schemas } from "../api/client";
import { forgetCached, useResource } from "../api/resource";
import { dropNote } from "../drill/Controls";
import { DemoButtons, EventCaption, ShortcutHelp } from "../drill/Demo";
import { EventList } from "../drill/EventList";
import { Gauges } from "../drill/Gauges";
import { HoleMap } from "../drill/HoleMap";
import { LiveLog, recordBand } from "../drill/LiveLog";
import type { Reading } from "../drill/motion";
import { advance, closedAt, deepest, eventsAt, momentAt, recordedOf, rowsUpTo, spanOf, takeRows } from "../drill/replay";
import { ROCK_VIEWS, type RockView } from "../drill/rock";
import { RockLegend, RockSwitch } from "../drill/RockView";
import { consoleMeta } from "../drill/theme";
import { cycle } from "../drill/shortcuts";
import { useRock } from "../drill/useRock";
import { useShortcuts } from "../drill/useShortcuts";
import { warningsOf } from "../drill/warning";
import { formatDuration } from "../format";
import type { LogLine, Status } from "../manual/live";
import { type CameraName, CAMERAS } from "../rig/camera";
import { useMeta } from "../state/meta";
import { useSession } from "../state/session";
import { S } from "../strings";

const DrillScene = lazy(() => import("../drill/DrillScene"));

type HoleTable = Schemas["HoleTable"];
type Cell = number | string | null;
type Columns = Record<string, Cell[] | undefined>;

const T = S.drill;
const R = S.replay;
export const REPLAY_SPEEDS = [1, 10, 60, 300] as const;
const TICK_MS = 100;

const finite = (cell: Cell | undefined): number | null => (typeof cell === "number" && Number.isFinite(cell) ? cell : null);

/** A hole without a site to stand in: the hole as a bar, as deep as the record says. */
function HoleOnly({ length_m, bottom_m, state }: { length_m: number; bottom_m: number; state: string }) {
  const share = length_m > 0 ? Math.min(1, Math.max(0, bottom_m / length_m)) : 0;
  const top = 34;
  const tall = 300;
  return (
    <div className="hole-only" data-testid="hole-only" data-bit={bottom_m.toFixed(3)} data-state={state}>
      <svg viewBox="0 0 220 360" role="img" aria-label={R.holeOnly}>
        <line x1="20" y1={top} x2="200" y2={top} className="hole-only-ground" />
        <rect x="96" y={top} width="28" height={tall} className="hole-only-plan" />
        <rect x="96" y={top} width="28" height={tall * share} className="hole-only-made" />
        <path d={`M92 ${top + tall * share} h36 l-18 12 z`} className="hole-only-bit" />
        <text x="134" y={top + 4} className="hole-only-text">
          0 m
        </text>
        <text x="134" y={top + tall + 4} className="hole-only-text">
          {length_m.toFixed(1)} m
        </text>
      </svg>
      <p>{R.noSite}</p>
    </div>
  );
}

export function Replay() {
  const { runId = "" } = useParams();
  const [query, setQuery] = useSearchParams();
  const meta = useMeta((state) => state.meta);
  const setReview = useSession((state) => state.setReview);
  const base = `/runs/${encodeURIComponent(runId)}`;
  const run = useResource<RunSummary>(base);
  const described = useResource<Schemas["RunSite"]>(`${base}/site`);
  const site = described.data?.site ?? null;
  const rig = described.data?.rig ?? null;
  useEffect(() => {
    if (run.data) setReview(runId);
  }, [run.data, runId, setReview]);

  const holeIds = useMemo(() => ((run.data?.holes.hole_id ?? []) as Cell[]).map(String), [run.data]);
  const asked = query.get("hole");
  const holeId = asked && holeIds.includes(asked) ? asked : (holeIds[0] ?? null);
  const order = holeId === null ? -1 : holeIds.indexOf(holeId);
  const holeBase = holeId === null || !run.data?.has_time_log ? null : `${base}/holes/${encodeURIComponent(holeId)}`;

  const [camera, setCamera] = useState<CameraName>("section");
  const [follow, setFollow] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<number>(10);
  // Rock view: the saved rock is asked for only once it is switched on.
  const canShowRock = !!run.data?.has_truth && !!run.data.has_geology && site !== null;
  const [rockView, setRockView] = useState<RockView>("hidden");
  const rockOn = canShowRock && rockView !== "hidden";
  const rock = useRock(`${base}/geology`, rockOn, { truth: true });

  const sample = useResource<Schemas["SampleTable"]>(holeBase && `${holeBase}/sample`);
  const interval = useResource<HoleTable>(holeBase && `${holeBase}/interval`, rockOn ? { truth: true } : undefined);
  const events = useResource<HoleTable>(holeBase && `${holeBase}/events`);
  const predicted = useResource<HoleTable>(holeBase && run.data?.has_prediction ? `${holeBase}/prediction` : null);
  useEffect(() => {
    // Hidden again: the screen drops the rock that it holds of this record.
    if (!rockOn && holeBase) forgetCached(`${holeBase}/interval?truth`);
  }, [rockOn, holeBase]);

  const record = useMemo(() => (sample.data ? recordedOf(sample.data.columns as Columns) : null), [sample.data]);
  const span = useMemo<[number, number]>(() => (record ? spanOf(record) : [0, 0]), [record]);
  // The time of the record that is shown, kept with its hole: another hole starts at its start.
  const [at, setAt] = useState<{ hole: string | null; t_s: number }>({ hole: null, t_s: 0 });
  // Moves of the time by hand: the events that they pass are not news for the caption.
  const [seeks, setSeeks] = useState(0);
  const time_s = at.hole === holeId ? Math.min(span[1], Math.max(span[0], at.t_s)) : span[0];
  const moment = useMemo(() => (record ? momentAt(record, time_s) : null), [record, time_s]);

  const chooseHole = (next: string) => {
    setQuery({ hole: next }, { replace: true });
  };

  // Playing: the time of the record moves with the clock of the screen.
  useEffect(() => {
    if (!playing || !record || holeId === null) return;
    let last = performance.now();
    const timer = window.setInterval(() => {
      const now = performance.now();
      const step = now - last;
      last = now;
      setAt((was) => ({ hole: holeId, t_s: advance(was.hole === holeId ? was.t_s : span[0], step, speed, span) }));
    }, TICK_MS);
    return () => window.clearInterval(timer);
  }, [playing, record, holeId, speed, span]);
  // The end of a hole: the next one follows; after the last one the replay stops.
  const atEnd = record !== null && record.t_s.length > 0 && time_s >= span[1];
  useEffect(() => {
    if (!playing || !atEnd) return;
    const next = holeIds[order + 1];
    if (next !== undefined) setQuery({ hole: next }, { replace: true });
    else setPlaying(false);
  }, [playing, atEnd, holeIds, order, setQuery]);

  // The start of the hole on the clock of the record, for the clock of the hole.
  const start_s = finite((run.data?.holes.t_start_s as Cell[] | undefined)?.[order]) ?? span[0];
  const siteIndex = site && holeId !== null ? site.holes.findIndex((item) => item.hole_id === holeId) : -1;
  const planned_m = finite((run.data?.holes.plan_length_m as Cell[] | undefined)?.[order]);
  const length_m = (siteIndex >= 0 ? site!.holes[siteIndex]!.length_m : planned_m) ?? (record ? deepest(record) : 0);
  const bottom_m = moment?.bottom_m ?? 0;

  // The depth log as far as the hole had gone; rebuilt only when a row is added.
  const columns = interval.data?.columns as Columns | undefined;
  const closed = useMemo(() => (columns ? closedAt(columns, bottom_m) : []), [columns, bottom_m]);
  const rows = closed.length;
  const intervals = useMemo(() => (columns ? rowsUpTo(columns, bottom_m) : []), [columns, rows]);
  const prediction = useMemo(() => {
    const table = predicted.data?.columns as Columns | undefined;
    if (!table || Object.keys(table).length === 0) return null;
    return { columns: takeRows(table, closedAt(table, bottom_m)) };
  }, [predicted.data, rows]);
  const truth = (interval.data as { truth?: Columns | null } | null)?.truth ?? null;
  const band = useMemo(() => {
    if (!meta || !rockOn || !columns || !truth) return null;
    const shown = rockView === "drilled" ? closed : (columns.to_md_m ?? []).map((_, i) => i);
    if (shown.length === 0) return null;
    return recordBand(consoleMeta(meta), takeRows(columns, shown), takeRows(truth, shown));
  }, [meta, rockOn, rockView, columns, truth, rows]);

  // Events that had begun, and the recorded commands that had been given.
  const eventColumns = events.data?.columns as Columns | undefined;
  const commands = useMemo(() => (run.data?.commands ?? []).filter((item) => item.hole_id === holeId), [run.data, holeId]);
  const { lines, open } = useMemo(() => {
    const made: LogLine[] = [];
    const going: Status["open_events"] = [];
    if (eventColumns) {
      const found = eventsAt(eventColumns, time_s);
      for (const i of found.begun) {
        made.push({
          key: i,
          kind: "event",
          type: String(eventColumns.type?.[i] ?? ""),
          t_s: (finite(eventColumns.t_start_s?.[i]) ?? start_s) - start_s,
          md_m: finite(eventColumns.md_start_m?.[i]),
          text: String(eventColumns.result?.[i] ?? ""),
        });
      }
      for (const i of found.open) {
        going.push({
          type: String(eventColumns.type?.[i] ?? ""),
          t_start_s: finite(eventColumns.t_start_s?.[i]) ?? start_s,
          md_start_m: finite(eventColumns.md_start_m?.[i]),
        });
      }
    }
    commands.forEach((item, k) => {
      if (item.t_s <= time_s - start_s) {
        made.push({ key: 100000 + k, kind: "command", type: item.type, t_s: item.t_s, md_m: null, text: item.note ?? "", taken: item.taken });
      }
    });
    made.sort((a, b) => (a.t_s ?? 0) - (b.t_s ?? 0));
    return { lines: made, open: going };
  }, [eventColumns, commands, time_s, start_s]);

  const reading = useMemo<Reading | null>(
    () => (moment && holeId !== null ? { hole: holeId, md_m: moment.md_m, t_s: moment.t_s, state: moment.state, rods: moment.rods } : null),
    [moment, holeId],
  );
  const ends = useMemo(() => {
    const made: Record<string, number> = {};
    if (!site) return made;
    holeIds.slice(0, Math.max(order, 0)).forEach((id) => {
      const hole = site.holes.find((item) => item.hole_id === id);
      if (hole) made[id] = hole.length_m;
    });
    return made;
  }, [site, holeIds, order]);

  // The keys (design 8): the same as on the drill screen, on the record.
  useShortcuts({
    toggle: () => {
      if (!record || holeId === null) return;
      if (!playing && atEnd) setAt({ hole: holeId, t_s: span[0] });
      setPlaying(!playing);
    },
    speed: (index) => {
      const value = REPLAY_SPEEDS[index];
      if (value !== undefined) setSpeed(value);
    },
    rock: () => {
      if (canShowRock) setRockView(cycle(ROCK_VIEWS, rockView));
    },
    camera: () => setCamera((now) => cycle(CAMERAS, now)),
    next: () => {
      const next = holeIds[order + 1];
      if (next !== undefined) chooseHole(next);
    },
  });

  if (run.failed) {
    return (
      <div className="console console-page">
        <div className="console-notice" role="alert" data-testid="replay-missing">
          <strong>{R.missing}</strong>
          <Link to="/">{T.toSites}</Link>
        </div>
      </div>
    );
  }
  if (run.data && !run.data.has_time_log) {
    return (
      <div className="console console-page">
        <div className="console-notice" role="status" data-testid="replay-no-time-log">
          <strong>{R.noTimeLog}</strong>
          <Link to={`/runs/${encodeURIComponent(runId)}`}>{S.review.analyse}</Link>
        </div>
      </div>
    );
  }
  if (!meta || !run.data || !described.data || !record || !moment || !reading || holeId === null) {
    return (
      <div className="console console-page">
        <p className="console-wait">{S.common.loading}</p>
      </div>
    );
  }

  const gauges = described.data.gauges;
  const warnings = warningsOf(described.data, moment.state, open).map((code) => T.states[code] ?? S.events[code] ?? code);
  const clock_s = moment.t_s - start_s;
  const play = () => {
    // From the end, playing starts the hole again.
    if (atEnd) setAt({ hole: holeId, t_s: span[0] });
    setPlaying(true);
  };
  return (
    <div
      className="console console-page"
      data-testid="replay"
      data-hole={holeId}
      data-time={moment.t_s}
      data-index={moment.index}
      data-state={moment.state}
      data-playing={playing}
      data-site={site ? site.kind : ""}
    >
      <header className="console-head">
        <span className="console-mark" data-testid="replay-mark">
          {R.mark}
        </span>
        <h1 className="console-title" data-testid="replay-title">
          {run.data.name}
        </h1>
        <label className="console-hole">
          <span className="visually-hidden">{R.hole}</span>
          <select value={holeId} data-testid="replay-hole" onChange={(event) => chooseHole(event.target.value)}>
            {holeIds.map((id, k) => (
              <option key={id} value={id}>
                {T.holeOf(k + 1, holeIds.length, id)}
              </option>
            ))}
          </select>
        </label>
        <span className={playing ? "lamp lamp-on" : "lamp"} data-testid="replay-state">
          {T.states[moment.state] ?? moment.state}
        </span>
        <span className="console-clock" data-testid="replay-clock" title={T.clock}>
          {formatDuration(clock_s)}
        </span>
        <span className="console-rods">{rig?.rod_length_m != null && moment.rods != null ? T.rods(moment.rods) : ""}</span>
        <span
          className={warnings.length > 0 ? "lamp lamp-warning lamp-on" : "lamp lamp-warning"}
          role="status"
          data-testid="replay-warning"
          data-on={warnings.length > 0}
        >
          {warnings.length > 0 ? `${T.warning} · ${warnings.join(", ")}` : T.warningOff}
        </span>
        {canShowRock ? <RockSwitch view={rockView} onChoose={setRockView} /> : <span className="console-rock" />}
        <span className="console-end">
          <DemoButtons />
          <Link className="cbtn" data-testid="replay-review" to={`/review/${encodeURIComponent(runId)}`}>
            {R.toReview}
          </Link>
        </span>
      </header>

      <div className="console-body">
        <aside className="console-side">
          {site && <HoleMap site={site} current={holeId} ends={ends} />}
          <EventList lines={lines} open={open} />
        </aside>
        <section className="console-scene" aria-label={T.scene}>
          {site && rig && siteIndex >= 0 ? (
            <>
              <Suspense fallback={null}>
                <DrillScene
                  site={site}
                  rig={rig}
                  index={siteIndex}
                  reading={reading}
                  bottom_m={bottom_m}
                  ends={ends}
                  running={playing}
                  camera={camera}
                  follow={follow}
                  warningStates={described.data.warning_states}
                  rockView={rockOn ? rockView : "hidden"}
                  rock={rock.grid}
                  rockColors={rock.colors}
                />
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
              {rockOn && <RockLegend rock={rock} />}
            </>
          ) : (
            <HoleOnly length_m={length_m} bottom_m={bottom_m} state={moment.state} />
          )}
          <EventCaption lines={lines} open={open} rockOn={false} scope={`${runId}:${holeId}:${seeks}`} />
          <ShortcutHelp speeds={REPLAY_SPEEDS.map((value) => `${value}×`)} />
        </section>
        <LiveLog
          key={holeId}
          meta={meta}
          gauges={gauges}
          channels={run.data.channels}
          length_m={length_m}
          intervals={intervals}
          band={band}
          prediction={prediction}
          title={R.log}
        />
      </div>
      <footer className="console-foot">
        <div className="foot-run">
          <div className="depth-readout">
            <span className="depth-label">{T.depth}</span>
            <span className="depth-value" data-testid="replay-depth">
              {bottom_m.toFixed(2)}
            </span>
            <span className="depth-unit">m</span>
          </div>
          <div className="console-buttons">
            {playing ? (
              <button className="cbtn cbtn-main" data-testid="replay-pause" onClick={() => setPlaying(false)}>
                {T.pause}
              </button>
            ) : (
              <button className="cbtn cbtn-main" data-testid="replay-play" onClick={play}>
                {R.play}
              </button>
            )}
            <div className="segmented" role="radiogroup" aria-label={T.speed}>
              {REPLAY_SPEEDS.map((value) => (
                <button
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={speed === value}
                  className={speed === value ? "segment on" : "segment"}
                  data-testid={`replay-speed-${value}`}
                  onClick={() => setSpeed(value)}
                >
                  {value}×
                </button>
              ))}
            </div>
          </div>
          <label className="replay-time">
            <span>{R.time}</span>
            <input
              type="range"
              min={span[0]}
              max={span[1]}
              step={0.1}
              value={time_s}
              data-testid="replay-time"
              onChange={(event) => {
                setSeeks((count) => count + 1);
                setAt({ hole: holeId, t_s: Number(event.target.value) });
              }}
            />
            <span className="replay-span" data-testid="replay-span">
              {formatDuration(clock_s)} / {formatDuration(span[1] - start_s)}
            </span>
          </label>
        </div>
        <Gauges gauges={gauges} latest={moment.latest} />
        <div className="foot-controls foot-recorded" data-testid="recorded">
          <h2>{R.recorded}</h2>
          <p className="recorded-mode" data-testid="recorded-mode">
            {moment.mode ? T.modeNow(S.scenario.choices[moment.mode] ?? moment.mode) : R.noMode}
          </p>
          {commands.length === 0 ? (
            <p className="recorded-none">{R.noCommands}</p>
          ) : (
            <ol className="recorded-list">
              {commands.map((item, k) => (
                <li key={k} data-past={item.t_s <= clock_s ? 1 : 0} data-type={item.type} data-taken={item.taken ? 1 : 0}>
                  <span className="event-row-time">{formatDuration(item.t_s)}</span>
                  <span className={item.taken ? "" : "event-row-dropped"}>
                    {T.commandNames[item.type] ?? item.type} · {item.taken ? T.taken : T.dropped}
                    {!item.taken && item.note ? ` (${dropNote(item.note)})` : ""}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </div>
      </footer>
    </div>
  );
}
