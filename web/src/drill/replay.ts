// Replay (docs/PHASE5.md, design 9): what a saved time log says at a moment. Pure.
// Nothing is computed from the values: the record is looked up at a time.

import type { Interval, Value } from "../manual/live";

type Cell = number | string | null;
type Columns = Record<string, Cell[] | undefined>;

/** The time log of one hole as the replay reads it. */
export interface Recorded {
  t_s: number[];
  md_m: Value[];
  bottom_m: Value[];
  state: string[];
  rods: Value[];
  mode: (string | null)[];
  values: Record<string, Value[]>; // every other numeric column, by its name
}

const number = (cell: Cell | undefined): Value => (typeof cell === "number" && Number.isFinite(cell) ? cell : null);
const NOT_VALUES = new Set(["t_s", "md_m", "bottom_m", "state", "rod_count", "pass_id", "seq", "mode", "quality"]);

/** A sample table of the server as a record. Rows without a time are left out. */
export function recordedOf(columns: Columns): Recorded {
  const time = columns.t_s ?? [];
  const keep = time.flatMap((cell, i) => (number(cell) == null ? [] : [i]));
  const pick = (name: string): Value[] => {
    const column = columns[name];
    return keep.map((i) => number(column?.[i]));
  };
  const values: Record<string, Value[]> = {};
  for (const name of Object.keys(columns)) if (!NOT_VALUES.has(name)) values[name] = pick(name);
  return {
    t_s: keep.map((i) => time[i] as number),
    md_m: pick("md_m"),
    bottom_m: pick("bottom_m"),
    state: keep.map((i) => String(columns.state?.[i] ?? "")),
    rods: pick("rod_count"),
    mode: keep.map((i) => (typeof columns.mode?.[i] === "string" ? (columns.mode[i] as string) : null)),
    values,
  };
}

/** Index of the last sample at or before a time; the first sample before the record starts. */
export function indexAt(t_s: number[], time_s: number): number {
  let low = 0;
  let high = t_s.length - 1;
  if (high < 0) return -1;
  while (low < high) {
    const middle = (low + high + 1) >> 1;
    if (t_s[middle]! <= time_s) low = middle;
    else high = middle - 1;
  }
  return low;
}

export interface Moment {
  index: number;
  t_s: number;
  md_m: Value;
  bottom_m: Value;
  state: string;
  rods: Value;
  mode: string | null;
  latest: Record<string, Value>;
}

/** The record at a time: the sample that was the last one then. */
export function momentAt(record: Recorded, time_s: number): Moment | null {
  const index = indexAt(record.t_s, time_s);
  if (index < 0) return null;
  const latest: Record<string, Value> = {};
  for (const [name, column] of Object.entries(record.values)) latest[name] = column[index] ?? null;
  return {
    index,
    t_s: record.t_s[index]!,
    md_m: record.md_m[index] ?? null,
    bottom_m: record.bottom_m[index] ?? null,
    state: record.state[index] ?? "",
    rods: record.rods[index] ?? null,
    mode: record.mode[index] ?? null,
    latest,
  };
}

/** The span of a record, s. */
export function spanOf(record: Recorded): [number, number] {
  return record.t_s.length === 0 ? [0, 0] : [record.t_s[0]!, record.t_s[record.t_s.length - 1]!];
}

/** The time after `wall_ms` of playing at a speed, kept inside the record. */
export function advance(time_s: number, wall_ms: number, speed: number, [start, end]: [number, number]): number {
  return Math.min(end, Math.max(start, time_s + (wall_ms / 1000) * speed));
}

/** The deepest that the hole of a record goes (its length, where the plan gives none). */
export function deepest(record: Recorded): number {
  let most = 0;
  for (const value of record.bottom_m) if (value != null && value > most) most = value;
  return most;
}

/** Indices of the rows of a depth table that end at or above a depth (null: none). */
export function closedAt(columns: Columns, depth_m: number | null): number[] {
  if (depth_m == null) return [];
  return (columns.to_md_m ?? []).flatMap((cell, i) => {
    const end = number(cell);
    return end != null && end <= depth_m + 1e-9 ? [i] : [];
  });
}

/** Some rows of a table, as columns. */
export function takeRows<T extends Columns>(columns: T, rows: number[]): T {
  const out: Columns = {};
  for (const [name, column] of Object.entries(columns)) out[name] = column && rows.map((i) => column[i] ?? null);
  return out as T;
}

/** The rows of a depth log that were closed at a depth, as the live log holds them. */
export function rowsUpTo(columns: Columns, depth_m: number | null): Interval[] {
  const names = Object.keys(columns);
  return closedAt(columns, depth_m).map((i) => {
    const row: Interval = {};
    for (const name of names) row[name] = columns[name]?.[i] ?? null;
    return row;
  });
}

/** Events of a record that had begun at a time, and those going on then. */
export function eventsAt(columns: Columns, time_s: number): { begun: number[]; open: number[] } {
  const begun: number[] = [];
  const open: number[] = [];
  (columns.t_start_s ?? []).forEach((cell, i) => {
    const start = number(cell);
    if (start == null || start > time_s) return;
    begun.push(i);
    const end = number(columns.t_end_s?.[i]);
    if (end != null && end > time_s) open.push(i);
  });
  return { begun, open };
}
