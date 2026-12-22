// From the tables of one hole to what the tracks draw. Pure functions: they pick
// columns, convert to display units with the server's coefficients and group rows.
// Track order and colours are those of the server (/api/meta).

import type { Meta } from "../api/client";
import {
  type Cell,
  type Columns,
  extent,
  findInterval,
  hasValues,
  nearest,
  NO_UNIT,
  numbers,
  robustLimit,
  runs,
  texts,
  toDisplay,
  type Unit,
} from "./data";
import { bitsPresent, hasBit, type QualityBit } from "./quality";
import { type Domain, niceDomain } from "./scale";

export type Axis = "depth" | "time";
export type Role = "measured" | "truth" | "command" | "bottom" | "prediction" | "variant";

/** Where the rows of a series lie on the main axis. */
export type Geometry =
  | { kind: "steps"; from: Float64Array; to: Float64Array; pass: Float64Array }
  | { kind: "points"; at: Float64Array; pass: Float64Array };

export interface Series {
  role: Role;
  name: string; // column
  values: Float64Array; // display unit; NaN is a blank
  geometry: Geometry;
  lower?: Float64Array; // band of a prediction
  upper?: Float64Array;
  notes?: string[]; // per row: why a prediction was withheld
  model?: string; // model_id of a prediction
  slot?: number; // colour slot of a prediction, or of a run among several
}

export interface CurveTrack {
  type: "curve";
  key: string;
  title: string;
  unit: string;
  series: Series[];
  domain: Domain;
  reversed: boolean; // larger values lower (a depth)
}

export interface Segment {
  from: number;
  to: number;
  name: string;
  color: string;
}

export interface BandTrack {
  type: "band";
  key: string;
  title: string;
  lanes: { label: string; truth: boolean; segments: Segment[] }[];
}

export interface EventItem {
  from: number;
  to: number;
  type: string;
  truth: boolean;
  note: string;
}

export interface EventTrack {
  type: "events";
  key: string;
  title: string;
  items: EventItem[];
}

export interface QualityTrack {
  type: "quality";
  key: string;
  title: string;
  lanes: { bit: QualityBit; segments: [number, number][] }[];
}

export type Track = CurveTrack | BandTrack | EventTrack | QualityTrack;

export interface Table {
  columns: Columns;
  truth?: Columns | null;
}

export interface HoleTables {
  interval: Table;
  sample?: Table | null;
  events?: Table | null;
  prediction?: { columns: Columns } | null;
}

export interface Labels {
  lithology: string;
  state: string;
  stateTrue: string;
  events: string;
  quality: string;
  depth: string;
  measured: string;
  truth: string;
}

export interface BuildOptions {
  axis: Axis;
  truth: boolean;
  prediction: boolean;
  meta: Meta;
  labels: Labels;
}

export interface TrackSet {
  axis: Axis;
  tracks: Track[];
  extent: Domain; // of the main axis: depth in m or time in s
  rows: number;
}

type ChannelInfo = Meta["channels"][number];

function unitOf(channels: Map<string, ChannelInfo>, name: string): Unit {
  const channel = channels.get(name);
  if (!channel) return NO_UNIT;
  return { unit: channel.display_unit, factor: channel.factor, offset: channel.offset };
}

function titleOf(channels: Map<string, ChannelInfo>, name: string): string {
  return channels.get(name)?.meaning || name;
}

function stateColor(meta: Meta, state: string): string {
  const colors = meta.tracks.colors;
  if (state === "DRILL") return colors.state_drill;
  return meta.tracks.new_depth_states.includes(state) ? colors.state_new_depth : colors.state_other;
}

function curveDomain(series: Series[], reversed: boolean): Domain {
  if (reversed) {
    // A depth starts at its collar and holds every position.
    const found = extent(...series.map((item) => item.values));
    return found ? niceDomain(found[0], found[1], true) : [0, 1];
  }
  // As in the check plots: from zero to 1.25 times the 99th percentile, so that a
  // sensor spike does not flatten the curve. The band of a prediction is kept whole.
  let high = Number.NaN;
  let low = 0;
  for (const item of series) {
    const limit = robustLimit(item.values);
    if (!Number.isNaN(limit)) high = Number.isNaN(high) ? limit : Math.max(high, limit);
    const bounds = extent(...[item.lower, item.upper].filter((v): v is Float64Array => !!v));
    if (bounds) {
      high = Number.isNaN(high) ? bounds[1] : Math.max(high, bounds[1]);
      low = Math.min(low, bounds[0]);
    }
    const least = extent(item.values);
    if (least && least[0] < 0) low = Math.min(low, least[0]);
  }
  if (Number.isNaN(high)) return [0, 1];
  return niceDomain(low, Math.max(high, low + 1e-9), true);
}

function qualityTrack(
  values: Float64Array,
  start: (row: number) => number,
  end: (row: number) => number,
  pass: Float64Array,
  meta: Meta,
  title: string,
): QualityTrack | null {
  const present = bitsPresent(values, meta.quality_bits);
  if (present.length === 0) return null;
  const lanes = present.map((bit) => {
    const flags = Array.from(values, (value) => hasBit(value, bit.bit));
    const segments: [number, number][] = [];
    for (const run of runs(flags, (i) => pass[i] !== pass[i - 1])) {
      if (run.value) segments.push([start(run.first), end(run.last)]);
    }
    return { bit, segments };
  });
  return { type: "quality", key: "quality", title, lanes };
}

function predictionSeries(
  prediction: { columns: Columns } | null | undefined,
  units: (target: string) => Unit,
): Map<string, Series[]> {
  const byTarget = new Map<string, Series[]>();
  const columns = prediction?.columns;
  const targets = columns?.target;
  if (!columns || !targets) return byTarget;
  const models = texts(columns.model_id);
  const keys = new Map<string, number[]>();
  for (let i = 0; i < targets.length; i++) {
    const key = `${String(targets[i])}\u0000${models[i]}`;
    const rows = keys.get(key);
    if (rows) rows.push(i);
    else keys.set(key, [i]);
  }
  const modelSlots = new Map<string, number>();
  for (const [key, rows] of keys) {
    const [target = "", model = ""] = key.split("\u0000");
    if (!modelSlots.has(model)) modelSlots.set(model, modelSlots.size);
    const pick = (name: string): Cell[] => rows.map((row) => columns[name]?.[row] ?? null);
    const unit = units(target);
    const reasons = texts(pick("withheld_reason"));
    const series: Series = {
      role: "prediction",
      name: target,
      model,
      slot: modelSlots.get(model),
      values: toDisplay(numbers(pick("value")), unit),
      lower: toDisplay(numbers(pick("lower")), unit),
      upper: toDisplay(numbers(pick("upper")), unit),
      notes: reasons,
      geometry: {
        kind: "steps",
        from: numbers(pick("from_md_m")),
        to: numbers(pick("to_md_m")),
        pass: numbers(pick("pass_id")),
      },
    };
    // A withheld row carries no value: the reason says why.
    for (let i = 0; i < reasons.length; i++) {
      if (reasons[i]) series.values[i] = Number.NaN;
    }
    const list = byTarget.get(target);
    if (list) list.push(series);
    else byTarget.set(target, [series]);
  }
  return byTarget;
}

function eventItems(
  table: Table | null | undefined,
  start: string,
  end: string,
  truth: boolean,
): EventItem[] {
  const columns = truth ? table?.truth : table?.columns;
  if (!columns?.type) return [];
  const from = numbers(columns[start]);
  const to = numbers(columns[end]);
  const types = texts(columns.type);
  const notes = [texts(columns.result), texts(columns.cause), texts(columns.channel)];
  const out: EventItem[] = [];
  for (let i = 0; i < types.length; i++) {
    if (!Number.isFinite(from[i]!)) continue;
    const note = notes
      .map((column) => column[i] ?? "")
      .filter(Boolean)
      .join(" · ");
    out.push({
      from: from[i]!,
      to: Number.isFinite(to[i]!) ? to[i]! : from[i]!,
      type: types[i]!,
      truth,
      note,
    });
  }
  return out;
}

/** Tracks of the depth log of a hole: depth runs down, tracks side by side. */
export function depthTracks(tables: HoleTables, options: BuildOptions): TrackSet {
  const { meta, labels } = options;
  const channels = new Map(meta.channels.map((c) => [c.name, c]));
  const colors = meta.tracks.colors;
  const columns = tables.interval.columns;
  const truth = options.truth ? (tables.interval.truth ?? null) : null;
  const rows = columns.from_md_m?.length ?? 0;
  const from = numbers(columns.from_md_m, rows);
  const to = numbers(columns.to_md_m, rows);
  const pass = numbers(columns.pass_id, rows);
  const geometry: Geometry = { kind: "steps", from, to, pass };
  const newPass = (i: number) => pass[i] !== pass[i - 1];
  const tracks: Track[] = [];

  if (truth?.unit_name) {
    const ids = numbers(truth.unit_id, rows);
    const names = texts(truth.unit_name, rows);
    const segments = runs(names, newPass)
      .filter((run) => run.value !== "")
      .map((run) => ({
        from: from[run.first]!,
        to: to[run.last]!,
        name: run.value,
        color:
          colors.categorical[
            (Number.isFinite(ids[run.first]!) ? ids[run.first]! : 0) % colors.categorical.length
          ]!,
      }));
    tracks.push({
      type: "band",
      key: "lithology",
      title: labels.lithology,
      lanes: [{ label: "", truth: true, segments }],
    });
  }

  const predictions = options.prediction
    ? predictionSeries(tables.prediction, (target) => unitOf(channels, target))
    : new Map<string, Series[]>();
  const used = new Set<string>();
  for (const spec of meta.tracks.depth) {
    if (!hasValues(columns[spec.channel])) continue;
    const unit = unitOf(channels, spec.channel);
    const series: Series[] = [
      {
        role: "measured",
        name: spec.channel,
        values: toDisplay(numbers(columns[spec.channel], rows), unit),
        geometry,
      },
    ];
    if (truth && spec.truth && hasValues(truth[spec.truth])) {
      series.push({
        role: "truth",
        name: spec.truth,
        values: toDisplay(numbers(truth[spec.truth], rows), unit),
        geometry,
      });
    }
    for (const target of [spec.channel, spec.truth]) {
      if (target && predictions.has(target)) {
        series.push(...predictions.get(target)!);
        used.add(target);
      }
    }
    tracks.push({
      type: "curve",
      key: spec.channel,
      title: titleOf(channels, spec.channel),
      unit: unit.unit,
      series,
      domain: curveDomain(series, false),
      reversed: false,
    });
  }
  // A prediction of something that has no track of its own (a rock property, say)
  // gets one; with the truth data on, the true column of that name is drawn with it.
  for (const [target, list] of predictions) {
    if (used.has(target)) continue;
    const unit = unitOf(channels, target);
    const series: Series[] = [...list];
    if (truth && hasValues(truth[target])) {
      series.unshift({
        role: "truth",
        name: target,
        values: toDisplay(numbers(truth[target], rows), unit),
        geometry,
      });
    }
    tracks.push({
      type: "curve",
      key: `prediction:${target}`,
      title: titleOf(channels, target),
      unit: unit.unit,
      series,
      domain: curveDomain(series, false),
      reversed: false,
    });
  }

  if (hasValues(columns.state_main)) {
    const segments = runs(texts(columns.state_main, rows), newPass)
      .filter((run) => run.value !== "")
      .map((run) => ({
        from: from[run.first]!,
        to: to[run.last]!,
        name: run.value,
        color: stateColor(meta, run.value),
      }));
    tracks.push({
      type: "band",
      key: "state",
      title: labels.state,
      lanes: [{ label: "", truth: false, segments }],
    });
  }

  const items = [
    ...eventItems(tables.events, "md_start_m", "md_end_m", false),
    ...(options.truth ? eventItems(tables.events, "md_start_m", "md_end_m", true) : []),
  ];
  if (items.length > 0) {
    tracks.push({ type: "events", key: "events", title: labels.events, items });
  }

  const quality = qualityTrack(
    numbers(columns.quality, rows),
    (row) => from[row]!,
    (row) => to[row]!,
    pass,
    meta,
    labels.quality,
  );
  if (quality) tracks.push(quality);

  const range = extent(from, to) ?? [0, 1];
  return { axis: "depth", tracks, extent: [Math.min(0, range[0]), range[1]], rows };
}

/**
 * Depth tracks of the same hole in several runs: one line per run in every track, in
 * the colour slot of the run (strategy comparison).
 */
export function overlayTracks(tables: { name: string; columns: Columns }[], meta: Meta): TrackSet {
  const channels = new Map(meta.channels.map((c) => [c.name, c]));
  const geometries = tables.map(({ columns }) => {
    const rows = columns.from_md_m?.length ?? 0;
    const geometry: Geometry = {
      kind: "steps",
      from: numbers(columns.from_md_m, rows),
      to: numbers(columns.to_md_m, rows),
      pass: numbers(columns.pass_id, rows),
    };
    return { rows, geometry };
  });
  const tracks: Track[] = [];
  for (const spec of meta.tracks.depth) {
    const unit = unitOf(channels, spec.channel);
    const series: Series[] = [];
    tables.forEach(({ name, columns }, slot) => {
      if (!hasValues(columns[spec.channel])) return;
      const { rows, geometry } = geometries[slot]!;
      series.push({
        role: "variant",
        name,
        values: toDisplay(numbers(columns[spec.channel], rows), unit),
        geometry,
        slot,
      });
    });
    if (series.length === 0) continue;
    tracks.push({
      type: "curve",
      key: spec.channel,
      title: titleOf(channels, spec.channel),
      unit: unit.unit,
      series,
      domain: curveDomain(series, false),
      reversed: false,
    });
  }
  const bounds = geometries
    .map(({ geometry }) => (geometry.kind === "steps" ? extent(geometry.from, geometry.to) : null))
    .filter((found): found is [number, number] => found !== null);
  const low = Math.min(0, ...bounds.map((b) => b[0]));
  const high = bounds.length ? Math.max(...bounds.map((b) => b[1])) : 1;
  return { axis: "depth", tracks, extent: [low, high], rows: Math.max(0, ...geometries.map((g) => g.rows)) };
}

/** Tracks of the time log of a hole: time runs to the right, tracks stacked. */
export function timeTracks(tables: HoleTables, options: BuildOptions): TrackSet {
  const { meta, labels } = options;
  const channels = new Map(meta.channels.map((c) => [c.name, c]));
  const columns = tables.sample?.columns ?? {};
  const truth = options.truth ? (tables.sample?.truth ?? null) : null;
  const rows = columns.t_s?.length ?? 0;
  const at = numbers(columns.t_s, rows);
  const pass = numbers(columns.pass_id, rows);
  const geometry: Geometry = { kind: "points", at, pass };
  const newPass = (i: number) => pass[i] !== pass[i - 1];
  const tracks: Track[] = [];
  // A state lasts until the next sample.
  const until = (row: number) => (row + 1 < rows ? at[row + 1]! : at[row]!);

  const items = eventItems(tables.events, "t_start_s", "t_end_s", false);
  if (items.length > 0) {
    tracks.push({ type: "events", key: "events", title: labels.events, items });
  }

  const stateLanes: BandTrack["lanes"] = [];
  const band = (column: Cell[] | undefined, label: string, isTruth: boolean) => {
    if (!hasValues(column)) return;
    const segments = runs(texts(column, rows), newPass)
      .filter((run) => run.value !== "")
      .map((run) => ({
        from: at[run.first]!,
        to: until(run.last),
        name: run.value,
        color: stateColor(meta, run.value),
      }));
    stateLanes.push({ label, truth: isTruth, segments });
  };
  band(columns.state, labels.measured, false);
  if (truth) band(truth.state_true, labels.truth, true);
  if (stateLanes.length > 0) {
    if (stateLanes.length === 1) stateLanes[0]!.label = "";
    tracks.push({ type: "band", key: "state", title: labels.state, lanes: stateLanes });
  }

  // Depth: what the sensor reads, what the logger trusts, and the true positions.
  const depthSeries: Series[] = [];
  const depth = (column: Cell[] | undefined, name: string, role: Role) => {
    if (hasValues(column)) {
      depthSeries.push({ role, name, values: numbers(column, rows), geometry });
    }
  };
  depth(columns.md_m, "md_m", "measured");
  depth(columns.bottom_m, "bottom_m", "bottom");
  if (truth) {
    depth(truth.x_bit_m, "x_bit_m", "truth");
    depth(truth.h_bottom_m, "h_bottom_m", "truth");
  }
  if (depthSeries.length > 0) {
    tracks.push({
      type: "curve",
      key: "depth",
      title: labels.depth,
      unit: "m",
      series: depthSeries,
      domain: curveDomain(depthSeries, true),
      reversed: true,
    });
  }

  for (const spec of meta.tracks.time) {
    if (!hasValues(columns[spec.channel])) continue;
    const unit = unitOf(channels, spec.channel);
    const series: Series[] = [
      {
        role: "measured",
        name: spec.channel,
        values: toDisplay(numbers(columns[spec.channel], rows), unit),
        geometry,
      },
    ];
    if (spec.command && hasValues(columns[spec.command])) {
      // A command is in the unit of the channel that it commands.
      series.push({
        role: "command",
        name: spec.command,
        values: toDisplay(numbers(columns[spec.command], rows), unit),
        geometry,
      });
    }
    if (truth && spec.truth && hasValues(truth[spec.truth])) {
      series.push({
        role: "truth",
        name: spec.truth,
        values: toDisplay(numbers(truth[spec.truth], rows), unit),
        geometry,
      });
    }
    tracks.push({
      type: "curve",
      key: spec.channel,
      title: titleOf(channels, spec.channel),
      unit: unit.unit,
      series,
      domain: curveDomain(series, false),
      reversed: false,
    });
  }

  const quality = qualityTrack(
    numbers(columns.quality, rows),
    (row) => at[row]!,
    until,
    pass,
    meta,
    labels.quality,
  );
  if (quality) tracks.push(quality);

  const range = extent(at) ?? [0, 1];
  return { axis: "time", tracks, extent: [range[0], range[1]], rows };
}

/** Row of a series at a position of the main axis, or -1. */
export function rowAt(geometry: Geometry, position: number): number {
  if (geometry.kind === "steps") return findInterval(geometry.from, geometry.to, position);
  return nearest(geometry.at, position);
}

export interface Reading {
  role: Role;
  name: string;
  value: number; // NaN is a blank
  note?: string;
  slot?: number;
}

/** What the series of a curve track read at a position. */
export function readings(track: CurveTrack, position: number): Reading[] {
  return track.series.map((series) => {
    const row = rowAt(series.geometry, position);
    return {
      role: series.role,
      name: series.name,
      value: row < 0 ? Number.NaN : series.values[row]!,
      note: row < 0 ? undefined : series.notes?.[row] || undefined,
      slot: series.slot,
    };
  });
}

/** The segment of a lane that holds a position. */
export function segmentAt(segments: Segment[], position: number): Segment | null {
  for (const segment of segments) {
    if (position >= segment.from && position <= segment.to) return segment;
  }
  return null;
}
