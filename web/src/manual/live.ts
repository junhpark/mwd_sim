// Messages of manual control (docs/PHASE4.md, design 5) and what the screen keeps of
// them. Pure: the websocket itself is in state/live.ts.

import type { Schemas } from "../api/client";

export type Speed = number | "max";
export type Value = number | null;

export interface SettingInfo {
  name: string; // field of a `set` message: feed_pressure_bar, rpm, percussion_pressure_bar
  unit: string;
  low: Value;
  high: Value; // null: no upper limit
}

export interface OpenEvent {
  type: string;
  t_start_s: Value;
  md_start_m: Value;
}

export interface Status {
  type: "status";
  running: boolean;
  speed: Speed;
  hole_id: string;
  hole_open: boolean;
  end_reason: string | null;
  holes_done: number;
  holes_total: number;
  remaining: number;
  state: string;
  t_s: number;
  md_m: Value;
  bottom_m: number;
  rod_count: number; // of the logger
  mode: string;
  settings: Record<string, Value>; // null: the planned command holds
  planned: Record<string, Value>;
  open_events: OpenEvent[];
  commands: { taken: number; dropped: number };
  truth?: { bottom_true_m: number };
}

/** A change of the rock along a hole (truth): a unit boundary or a void. */
export interface RockMark {
  type: string;
  md_m: number;
  md_end_m?: number;
  cause?: string;
}

export interface HoleInfo {
  type: "hole";
  hole_id: string;
  index: number;
  length_m: number;
  collar_m: number[];
  theta_deg: number;
  az_deg: number;
  truth?: {
    md_m: number[];
    unit_id: number[];
    is_void: boolean[];
    units: string[];
    marks: RockMark[];
  };
}

export type Interval = Record<string, number | string | null>;

export interface EventRow {
  type: string;
  source: string;
  result: string;
  t_start_s: Value;
  t_end_s: Value;
  md_start_m: Value;
  md_end_m: Value;
}

export interface CommandRow {
  type: string;
  t_s: number;
  taken: boolean;
  note: string;
}

export interface Hello {
  type: "hello";
  session_id: string;
  name: string;
  title: string | null; // of the site card that the session was made from
  truth: boolean;
  site: Schemas["Site"];
  rig: Schemas["Rig"];
  gauges: Schemas["Gauge"][];
  warning_states: string[];
  warning_events: string[];
  config_id: string;
  method: string;
  channels: string[];
  sample_hz: number;
  settings: SettingInfo[];
  modes: string[];
  mode_targets: Record<string, string>;
  speeds: Speed[];
  abort_reasons: string[];
  holes: { hole_id: string; length_m: number }[];
  hole: HoleInfo;
  status: Status;
  intervals: Interval[];
  events: EventRow[];
  commands: CommandRow[];
}

export interface Samples {
  type: "samples";
  hole_id: string;
  t_s: number[];
  md_m: Value[];
  bottom_m: Value[];
  rop_m_s: Value[];
  state: string[];
  quality: number[];
  values: Record<string, Value[]>;
}

export interface HoleDone {
  type: "hole_done";
  hole_id: string;
  end_reason: string;
  t_s: number;
  bottom_m: number;
  remaining: number;
}

export type ServerMessage =
  | Hello
  | Samples
  | Status
  | HoleInfo
  | HoleDone
  | { type: "interval"; interval: Interval }
  | { type: "event"; event?: EventRow; command?: CommandRow; truth_event?: RockMark }
  | { type: "truth"; on: boolean }
  | { type: "finished"; run_id: string }
  | { type: "error"; code: string; message: string };

export type ClientMessage =
  | { type: "start" | "pause" | "next_hole" | "finish" }
  | { type: "speed"; value: Speed }
  | { type: "truth"; on: boolean }
  | ({ type: "set" } & Record<string, number | string>)
  | { type: "mode"; mode: string; rop_m_per_min?: number; rot_pressure_bar?: number }
  | { type: "command"; command: string; duration_s?: number; reason?: string };

/** One line of the list on the right: an event of the hole or what became of a command. */
export interface LogLine {
  key: number;
  kind: "event" | "command" | "truth"; // truth: a change of the rock (rock view on)
  type: string;
  t_s: Value;
  md_m: Value;
  text: string; // result of an event, note of a command
  taken?: boolean;
}

/** The last stretch of simulated time, for the small curves. */
export interface Recent {
  t: number[];
  series: Record<string, Value[]>;
}

export const WINDOW_S = 60;

export interface LiveData {
  hello: Hello | null;
  status: Status | null;
  hole: HoleInfo | null;
  intervals: Interval[];
  lines: LogLine[];
  recent: Recent;
  latest: Record<string, Value>;
  done: HoleDone | null;
  runId: string | null;
  error: string | null; // the last message that the server did not take
  truth: boolean; // rock view: the server sends the rock only while it is on
}

export const EMPTY: LiveData = {
  hello: null,
  status: null,
  hole: null,
  intervals: [],
  lines: [],
  recent: { t: [], series: {} },
  latest: {},
  done: null,
  runId: null,
  error: null,
  truth: false,
};

function eventLine(key: number, event: EventRow): LogLine {
  return {
    key,
    kind: "event",
    type: event.type,
    t_s: event.t_start_s,
    md_m: event.md_start_m,
    text: event.result ?? "",
  };
}

function commandLine(key: number, command: CommandRow): LogLine {
  return {
    key,
    kind: "command",
    type: command.type,
    t_s: command.t_s,
    md_m: null,
    text: command.note ?? "",
    taken: command.taken,
  };
}

function truthLine(key: number, mark: RockMark, t_s: Value): LogLine {
  return { key, kind: "truth", type: mark.type, t_s, md_m: mark.md_m, text: mark.cause ?? "" };
}

/** The samples of a message added to the window; older ones than WINDOW_S fall out. */
export function pushSamples(recent: Recent, message: Samples, window = WINDOW_S): Recent {
  const names = ["rop_m_s", ...Object.keys(message.values)];
  const columns: Record<string, Value[]> = { ...message.values, rop_m_s: message.rop_m_s };
  const t = recent.t.concat(message.t_s);
  const end = t[t.length - 1] ?? 0;
  let first = 0;
  while (first < t.length && t[first]! < end - window) first++;
  const series: Record<string, Value[]> = {};
  for (const name of names) {
    // A series that starts late is padded with blanks so that it lines up with t.
    const before = recent.series[name] ?? new Array<Value>(recent.t.length).fill(null);
    series[name] = before.concat(columns[name] ?? []).slice(first);
  }
  return { t: t.slice(first), series };
}

function lastValues(message: Samples): Record<string, Value> {
  const i = message.t_s.length - 1;
  const out: Record<string, Value> = { rop_m_s: message.rop_m_s[i] ?? null };
  for (const [name, values] of Object.entries(message.values)) out[name] = values[i] ?? null;
  return out;
}

/** What the screen keeps after a message of the server. */
export function apply(data: LiveData, message: ServerMessage): LiveData {
  switch (message.type) {
    case "hello": {
      const events = message.events.map((event, i) => eventLine(i, event));
      const commands = message.commands.map((c, i) => commandLine(events.length + i, c));
      const lines = [...events, ...commands]
        .sort((a, b) => (a.t_s ?? 0) - (b.t_s ?? 0))
        .map((line, key) => ({ ...line, key }));
      return {
        ...EMPTY,
        hello: message,
        status: message.status,
        hole: message.hole,
        intervals: message.intervals,
        lines,
        truth: message.truth,
      };
    }
    case "status":
      return { ...data, status: message };
    case "hole":
      // The hole in progress again (rock view was switched on: its rock comes with it):
      // what the screen has of the hole stays.
      if (data.hole && data.hole.hole_id === message.hole_id && data.hole.index === message.index) return { ...data, hole: message };
      // A new hole: the log, the list and the curves start again.
      return { ...data, hole: message, intervals: [], lines: [], recent: EMPTY.recent, latest: {}, done: null };
    case "samples":
      if (message.t_s.length === 0) return data;
      return { ...data, recent: pushSamples(data.recent, message), latest: lastValues(message) };
    case "interval":
      return { ...data, intervals: [...data.intervals, message.interval] };
    case "truth": {
      if (message.on) return { ...data, truth: true };
      // Rock view is off: what the screen has of the rock is dropped.
      const hole = data.hole && { ...data.hole };
      if (hole) delete hole.truth;
      const status = data.status && { ...data.status };
      if (status) delete status.truth;
      const lines = data.lines.filter((line) => line.kind !== "truth");
      return { ...data, truth: false, hole, status, lines };
    }
    case "event": {
      const key = (data.lines[data.lines.length - 1]?.key ?? -1) + 1;
      const line = message.event
        ? eventLine(key, message.event)
        : message.command
          ? commandLine(key, message.command)
          : message.truth_event
            ? truthLine(key, message.truth_event, data.status?.t_s ?? null)
            : null;
      return line ? { ...data, lines: [...data.lines, line] } : data;
    }
    case "hole_done":
      return { ...data, done: message };
    case "finished":
      return { ...data, runId: message.run_id };
    case "error":
      return { ...data, error: message.message };
  }
}

/** The closed intervals as the columns of a depth log table. */
export function intervalColumns(intervals: Interval[]): Record<string, (number | string | null)[]> {
  const columns: Record<string, (number | string | null)[]> = {};
  for (const name of Object.keys(intervals[0] ?? {})) columns[name] = intervals.map((row) => row[name] ?? null);
  return columns;
}

/** Runs of one rock unit (or of open space) along the hole, for the strip beside the depth bar. */
export function rockRuns(
  truth: NonNullable<HoleInfo["truth"]>,
  length_m: number,
): { from: number; to: number; unit: number; open: boolean }[] {
  const { md_m, unit_id, is_void } = truth;
  const out: { from: number; to: number; unit: number; open: boolean }[] = [];
  for (let i = 0; i < md_m.length; i++) {
    // Samples are the middles of the pieces: a piece ends halfway to the next sample.
    const from = i === 0 ? 0 : (md_m[i - 1]! + md_m[i]!) / 2;
    const to = i === md_m.length - 1 ? length_m : (md_m[i]! + md_m[i + 1]!) / 2;
    const last = out[out.length - 1];
    if (last && last.unit === unit_id[i] && last.open === is_void[i]) last.to = to;
    else out.push({ from, to, unit: unit_id[i]!, open: is_void[i]! });
  }
  return out;
}

/** Bounds and step of the slider of a setting. */
export function sliderRange(setting: SettingInfo, planned: Value): { min: number; max: number; step: number } {
  const high = setting.high ?? Math.max(1, (planned ?? 1) * 2);
  const step = high > 50 ? 1 : 0.1;
  // A command needs a value above zero.
  const min = setting.low && setting.low > 0 ? setting.low : step;
  return { min, max: high, step };
}
