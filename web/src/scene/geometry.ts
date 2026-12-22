// Shapes of the 3D view as plain coordinates in ENU: structures, hole paths and
// the picking of a hole on the screen.

import type { Vec3 } from "./grid";

const sub = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a: Vec3, b: Vec3): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: Vec3, b: Vec3): Vec3 => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
];
const scaled = (a: Vec3, s: number): Vec3 => [a[0] * s, a[1] * s, a[2] * s];
const added = (a: Vec3, b: Vec3): Vec3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];

function unit(a: Vec3): Vec3 {
  const length = Math.hypot(a[0], a[1], a[2]);
  return length > 0 ? scaled(a, 1 / length) : [0, 0, 1];
}

/** Two unit vectors that span the plane with the given normal. */
export function planeBasis(normal: Vec3): [Vec3, Vec3] {
  const n = unit(normal);
  const helper: Vec3 = Math.abs(n[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0];
  const u = unit(cross(helper, n));
  return [u, cross(n, u)];
}

/**
 * The polygon in which a plane cuts a box, corners in order around the normal.
 * Empty if the plane misses the box.
 */
export function planeInBox(point: Vec3, normal: Vec3, low: Vec3, high: Vec3): Vec3[] {
  const n = unit(normal);
  const corners: Vec3[] = [];
  for (let i = 0; i < 8; i++) {
    corners.push([i & 1 ? high[0] : low[0], i & 2 ? high[1] : low[1], i & 4 ? high[2] : low[2]]);
  }
  const found: Vec3[] = [];
  for (let i = 0; i < 8; i++) {
    for (const bit of [1, 2, 4]) {
      if (i & bit) continue; // every edge once, from its low end
      const a = corners[i]!;
      const b = corners[i | bit]!;
      const da = dot(sub(a, point), n);
      const db = dot(sub(b, point), n);
      if (da === 0 && db === 0) {
        found.push(a, b);
      } else if (da * db <= 0) {
        found.push(added(a, scaled(sub(b, a), da / (da - db))));
      }
    }
  }
  if (found.length < 3) return [];
  const centre = scaled(found.reduce(added, [0, 0, 0] as Vec3), 1 / found.length);
  const [u, v] = planeBasis(n);
  const angle = (p: Vec3) => Math.atan2(dot(sub(p, centre), v), dot(sub(p, centre), u));
  const sorted = [...found].sort((p, q) => angle(p) - angle(q));
  // A corner of the box lies on three edges: drop the repeats.
  return sorted.filter((p, i) => {
    const q = sorted[(i + sorted.length - 1) % sorted.length]!;
    return i === 0 || Math.hypot(...sub(p, q)) > 1e-9;
  });
}

/** A disc as a polygon of `count` corners. */
export function disc(centre: Vec3, normal: Vec3, radius: number, count = 48): Vec3[] {
  const [u, v] = planeBasis(normal);
  const out: Vec3[] = [];
  for (let i = 0; i < count; i++) {
    const a = (2 * Math.PI * i) / count;
    out.push(added(centre, added(scaled(u, radius * Math.cos(a)), scaled(v, radius * Math.sin(a)))));
  }
  return out;
}

export interface HoleLine {
  holeId: string;
  points: Vec3[]; // the collar (if known) and the middle of every depth interval, ENU
  md: number[]; // depth along the hole at every point
  values: number[]; // value at every point, NaN where blank
}

interface PathLike {
  hole_id: string;
  collar_m?: number[] | null;
  md_m: (number | null)[];
  points_m?: (number | null)[][] | null;
  values?: (number | null)[] | null;
}

/** The line of a hole from the answer of the server; null if it has no positions. */
export function holeLine(path: PathLike): HoleLine | null {
  const [e, n, u] = path.points_m ?? [];
  if (!e || !n || !u || e.length === 0) return null;
  const line: HoleLine = { holeId: path.hole_id, points: [], md: [], values: [] };
  const value = (i: number) => {
    const found = path.values?.[i];
    return typeof found === "number" ? found : Number.NaN;
  };
  const collar = path.collar_m;
  if (collar && collar.length >= 3) {
    line.points.push([collar[0]!, collar[1]!, collar[2]!]);
    line.md.push(0);
    line.values.push(value(0));
  }
  for (let i = 0; i < e.length; i++) {
    const md = path.md_m[i];
    if (e[i] == null || n[i] == null || u[i] == null || md == null) continue;
    line.points.push([e[i]!, n[i]!, u[i]!]);
    line.md.push(md);
    line.values.push(value(i));
  }
  return line.points.length >= 2 ? line : null;
}

/** Position on a hole at a depth along it, held at the ends. */
export function pointAtDepth(line: HoleLine, md: number): Vec3 {
  const { points, md: depths } = line;
  const last = points.length - 1;
  if (md <= depths[0]!) return points[0]!;
  if (md >= depths[last]!) return points[last]!;
  let low = 0;
  let high = last;
  while (high - low > 1) {
    const mid = (low + high) >> 1;
    if (depths[mid]! <= md) low = mid;
    else high = mid;
  }
  const span = depths[high]! - depths[low]!;
  const f = span > 0 ? (md - depths[low]!) / span : 0;
  return added(points[low]!, scaled(sub(points[high]!, points[low]!), f));
}

/** Low and high corner of a set of points; null if there are none. */
export function boundsOf(points: Iterable<Vec3>): [Vec3, Vec3] | null {
  const low: Vec3 = [Infinity, Infinity, Infinity];
  const high: Vec3 = [-Infinity, -Infinity, -Infinity];
  for (const p of points) {
    for (let k = 0; k < 3; k++) {
      low[k] = Math.min(low[k]!, p[k]!);
      high[k] = Math.max(high[k]!, p[k]!);
    }
  }
  return Number.isFinite(low[0]) ? [low, high] : null;
}

/** Distance from a point to a segment on the screen. */
function segmentDistance(px: number, py: number, ax: number, ay: number, bx: number, by: number) {
  const dx = bx - ax;
  const dy = by - ay;
  const length2 = dx * dx + dy * dy;
  const t = length2 > 0 ? Math.min(1, Math.max(0, ((px - ax) * dx + (py - ay) * dy) / length2)) : 0;
  return Math.hypot(px - ax - t * dx, py - ay - t * dy);
}

export interface ScreenLine {
  id: string;
  xy: ArrayLike<number>; // x0, y0, x1, y1, ... in pixels; NaN for a point off the view
}

/** The line nearest to a point of the screen, if within `tolerance` pixels. */
export function pickLine(lines: ScreenLine[], x: number, y: number, tolerance: number): string | null {
  let best: string | null = null;
  let least = tolerance;
  for (const line of lines) {
    const { xy } = line;
    for (let i = 0; i + 3 < xy.length; i += 2) {
      const d = segmentDistance(x, y, xy[i]!, xy[i + 1]!, xy[i + 2]!, xy[i + 3]!);
      if (d <= least) {
        least = d;
        best = line.id;
      }
    }
  }
  return best;
}
