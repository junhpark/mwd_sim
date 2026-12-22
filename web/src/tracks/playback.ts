// The path that the crosshair follows when playing: bit depth against time.
// Pure functions.

import { type Columns, lowerBound, numbers } from "./data";

export interface Path {
  t: Float64Array; // rising, in s
  md: Float64Array; // bit depth in m at those times
}

/** From the time log: the depth sensor against time. */
export function pathFromSamples(columns: Columns): Path | null {
  const t = numbers(columns.t_s);
  const md = numbers(columns.md_m, t.length);
  if (t.length < 2) return null;
  // A blank depth takes the last known one.
  let last = 0;
  for (let i = 0; i < md.length; i++) {
    if (Number.isNaN(md[i]!)) md[i] = last;
    else last = md[i]!;
  }
  return { t, md };
}

/**
 * From the depth log alone: every interval takes the time that the log gives for it
 * (`t_total_s`); where the log gives none, the intervals take one second each, so the
 * crosshair simply moves down the hole.
 */
export function pathFromIntervals(columns: Columns): Path | null {
  const from = numbers(columns.from_md_m);
  const to = numbers(columns.to_md_m, from.length);
  const pass = numbers(columns.pass_id, from.length);
  const spent = numbers(columns.t_total_s, from.length);
  const rows: number[] = [];
  for (let i = 0; i < from.length; i++) {
    if (!(pass[i]! > 1)) rows.push(i); // the first pass
  }
  if (rows.length === 0) return null;
  const known = rows.every((i) => Number.isFinite(spent[i]!) && spent[i]! > 0);
  const t = new Float64Array(rows.length + 1);
  const md = new Float64Array(rows.length + 1);
  md[0] = from[rows[0]!]!;
  rows.forEach((row, k) => {
    t[k + 1] = t[k]! + (known ? spent[row]! : 1);
    md[k + 1] = to[row]!;
  });
  return { t, md };
}

/** Bit depth at a time (linear between the points of the path). */
export function mdAt(path: Path, time: number): number {
  const n = path.t.length;
  if (time <= path.t[0]!) return path.md[0]!;
  if (time >= path.t[n - 1]!) return path.md[n - 1]!;
  const i = lowerBound(path.t, time);
  const t0 = path.t[i - 1]!;
  const t1 = path.t[i]!;
  const share = t1 === t0 ? 0 : (time - t0) / (t1 - t0);
  return path.md[i - 1]! + share * (path.md[i]! - path.md[i - 1]!);
}

/** The first time at which the bit is at `md` or deeper; the end if it never is. */
export function timeAt(path: Path, md: number): number {
  for (let i = 0; i < path.md.length; i++) {
    if (path.md[i]! >= md) {
      if (i === 0) return path.t[0]!;
      const d0 = path.md[i - 1]!;
      const d1 = path.md[i]!;
      const share = d1 === d0 ? 0 : (md - d0) / (d1 - d0);
      return path.t[i - 1]! + share * (path.t[i]! - path.t[i - 1]!);
    }
  }
  return path.t[path.t.length - 1]!;
}

export function duration(path: Path): [number, number] {
  return [path.t[0]!, path.t[path.t.length - 1]!];
}
