// Reading the column tables of the API: numbers with blanks, unit conversion with the
// coefficients of the server, finding the row under the crosshair, runs of equal
// values and thinning of long series. Pure functions; no physics.

export type Cell = number | string | boolean | null;
export type Columns = Record<string, Cell[] | undefined>;

/** A column as numbers; a blank (null) or a text is NaN. */
export function numbers(column: Cell[] | undefined, length = column?.length ?? 0): Float64Array {
  const out = new Float64Array(length).fill(Number.NaN);
  if (!column) return out;
  for (let i = 0; i < length; i++) {
    const value = column[i];
    if (typeof value === "number") out[i] = value;
  }
  return out;
}

/** A column as texts; a blank is the empty text. */
export function texts(column: Cell[] | undefined, length = column?.length ?? 0): string[] {
  const out = new Array<string>(length).fill("");
  if (!column) return out;
  for (let i = 0; i < length; i++) {
    const value = column[i];
    if (value != null) out[i] = String(value);
  }
  return out;
}

export function hasValues(column: Cell[] | undefined): boolean {
  return !!column && column.some((value) => value != null);
}

export interface Unit {
  unit: string;
  factor: number;
  offset: number;
}

export const NO_UNIT: Unit = { unit: "", factor: 1, offset: 0 };

/** Stored (SI) values in the display unit: `value * factor + offset`. */
export function toDisplay(values: Float64Array, unit: Unit): Float64Array {
  if (unit.factor === 1 && unit.offset === 0) return values;
  const out = new Float64Array(values.length);
  for (let i = 0; i < values.length; i++) out[i] = values[i]! * unit.factor + unit.offset;
  return out;
}

/** [min, max] of the finite values, or null if there are none. */
export function extent(...series: Float64Array[]): [number, number] | null {
  let min = Infinity;
  let max = -Infinity;
  for (const values of series) {
    for (let i = 0; i < values.length; i++) {
      const value = values[i]!;
      if (value < min) min = value;
      if (value > max) max = value;
    }
  }
  return min <= max ? [min, max] : null;
}

/** The `q` quantile (0..1) of the finite values, by linear interpolation; NaN if none. */
export function quantile(values: Float64Array, q: number): number {
  const finite = values.filter((value) => Number.isFinite(value)).sort();
  if (finite.length === 0) return Number.NaN;
  const at = (finite.length - 1) * Math.min(1, Math.max(0, q));
  const low = Math.floor(at);
  const high = Math.ceil(at);
  return finite[low]! + (finite[high]! - finite[low]!) * (at - low);
}

/**
 * Upper end of a value axis that ignores sensor spikes: 1.25 times the 99th
 * percentile, as the check plots of io/plots.py do. NaN if there are no values.
 */
export function robustLimit(values: Float64Array): number {
  const high = quantile(values, 0.99);
  if (Number.isNaN(high)) return Number.NaN;
  return high > 0 ? 1.25 * high : 1;
}

/**
 * Row of the interval that holds `md` (from <= md < to); the last interval also takes
 * its end. With several passes over the same depth the first pass wins. -1 if none.
 */
export function findInterval(from: Float64Array, to: Float64Array, md: number): number {
  const n = from.length;
  if (n === 0 || !Number.isFinite(md)) return -1;
  // Rows of one pass are sorted by depth; passes follow each other. A linear scan over
  // pass starts would do, but holes have few hundred rows, so scan plainly.
  for (let i = 0; i < n; i++) {
    if (md >= from[i]! && md < to[i]!) return i;
  }
  for (let i = n - 1; i >= 0; i--) {
    if (md === to[i]) return i;
  }
  return -1;
}

/** Index of the value of a rising series that is nearest to `target`. -1 if empty. */
export function nearest(sorted: Float64Array, target: number): number {
  const n = sorted.length;
  if (n === 0 || !Number.isFinite(target)) return -1;
  let low = 0;
  let high = n - 1;
  while (high - low > 1) {
    const mid = (low + high) >> 1;
    if (sorted[mid]! <= target) low = mid;
    else high = mid;
  }
  return Math.abs(sorted[high]! - target) < Math.abs(target - sorted[low]!) ? high : low;
}

export interface Run<T> {
  value: T;
  first: number; // row of the first element
  last: number; // row of the last element
}

/** Stretches of equal neighbouring values; `breakAt(i)` forces a new run at row i. */
export function runs<T>(values: ArrayLike<T>, breakAt?: (index: number) => boolean): Run<T>[] {
  const out: Run<T>[] = [];
  for (let i = 0; i < values.length; i++) {
    const value = values[i]!;
    const current = out[out.length - 1];
    if (current && current.value === value && !(breakAt && breakAt(i))) current.last = i;
    else out.push({ value, first: i, last: i });
  }
  return out;
}

/**
 * Thin a series for drawing: for every bucket of positions (one screen pixel) keep the
 * first, the smallest, the largest and the last point, in the order they occur. Blanks
 * stay blanks, so gaps stay gaps. Returns indices into the series.
 */
export function thin(
  positions: Float64Array,
  values: Float64Array,
  start: number,
  end: number,
  bucketOf: (position: number) => number,
): number[] {
  const out: number[] = [];
  let bucket = Number.NaN;
  let first = -1;
  let last = -1;
  let low = -1;
  let high = -1;
  const flush = () => {
    if (first < 0) return;
    const picked = [first, low, high, last].sort((a, b) => a - b);
    for (let k = 0; k < picked.length; k++) {
      if (k === 0 || picked[k] !== picked[k - 1]) out.push(picked[k]!);
    }
    first = -1;
  };
  for (let i = start; i < end; i++) {
    const value = values[i]!;
    if (Number.isNaN(value)) {
      flush();
      out.push(i); // a blank breaks the line
      bucket = Number.NaN;
      continue;
    }
    const b = bucketOf(positions[i]!);
    if (b !== bucket) {
      flush();
      bucket = b;
      first = low = high = i;
    } else {
      if (value < values[low]!) low = i;
      if (value > values[high]!) high = i;
    }
    last = i;
  }
  flush();
  return out;
}

/** First index whose position is >= `target` in a rising series. */
export function lowerBound(sorted: Float64Array, target: number): number {
  let low = 0;
  let high = sorted.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (sorted[mid]! < target) low = mid + 1;
    else high = mid;
  }
  return low;
}
