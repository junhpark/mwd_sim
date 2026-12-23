// Rock view (docs/PHASE5.md, designs 3 and 4): the rock of the cut face as colours.
// Pure. The rock grid comes from the server once the user has switched rock view on;
// this module only looks cells up and decides which part of the face is shown.

import { type Grid, type Vec3 } from "../scene/grid";

export const ROCK_VIEWS = ["hidden", "drilled", "all"] as const;
/** hidden: one grey. drilled: the rock as far as the holes have gone. all: all of it. */
export type RockView = (typeof ROCK_VIEWS)[number];

export type RGB = [number, number, number];

export interface RockGrid {
  grid: Grid;
  units: ArrayLike<number>; // unit number of every cell, C order over [east, north, up]
  voids: ArrayLike<number> | null; // above zero: open space
}

/** Index of the cell that holds an ENU point; -1 outside the grid. */
export function cellAt(grid: Grid, point: Vec3): number {
  const index = [0, 0, 0];
  for (let k = 0; k < 3; k++) {
    const i = Math.floor((point[k]! - grid.origin[k]!) / grid.cell[k]!);
    if (i < 0 || i >= grid.shape[k]!) return -1;
    index[k] = i;
  }
  return (index[0]! * grid.shape[1] + index[1]!) * grid.shape[2] + index[2]!;
}

const length = (a: Vec3, b: Vec3) => Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);

/** Pixels of a panel: `pixel_m` a pixel, at most `most` along its longer side. */
export function panelSize(corners: Vec3[], pixel_m = 0.05, most = 384): [number, number] {
  const wide = length(corners[0]!, corners[1]!);
  const high = length(corners[0]!, corners[3]!);
  const scale = Math.min(1 / pixel_m, most / Math.max(wide, high, 1e-9));
  return [Math.max(1, Math.round(wide * scale)), Math.max(1, Math.round(high * scale))];
}

export interface Painted {
  width: number;
  height: number;
  full: Uint8Array; // RGBA of the whole rock; a pixel outside the grid has alpha 0
  points: Float32Array; // ENU of the middle of every pixel
}

/**
 * The rock on a panel with four corners (around its edge; the first is texture
 * coordinate (0, 0), the second (1, 0), the last (0, 1)). Rows run from the first
 * corner towards the last.
 */
export function paintPanel(
  corners: Vec3[],
  [width, height]: [number, number],
  rock: RockGrid,
  colorOf: (unit: number) => RGB,
  voidColor: RGB,
): Painted {
  const [origin, across, , up] = corners as [Vec3, Vec3, Vec3, Vec3];
  const full = new Uint8Array(width * height * 4);
  const points = new Float32Array(width * height * 3);
  for (let j = 0; j < height; j++) {
    const v = (j + 0.5) / height;
    for (let i = 0; i < width; i++) {
      const u = (i + 0.5) / width;
      const at = j * width + i;
      const point: Vec3 = [0, 0, 0];
      for (let k = 0; k < 3; k++) point[k] = origin[k]! + (across[k]! - origin[k]!) * u + (up[k]! - origin[k]!) * v;
      points.set(point, at * 3);
      const cell = cellAt(rock.grid, point);
      if (cell < 0) continue;
      const color = rock.voids && rock.voids[cell]! > 0 ? voidColor : colorOf(rock.units[cell]!);
      full.set([color[0], color[1], color[2], 255], at * 4);
    }
  }
  return { width, height, full, points };
}

/** How far a hole has gone, for what is shown of the rock. */
export interface Drilled {
  collar: Vec3;
  direction: Vec3; // unit
  depth_m: number;
  /** Holes of a fan spread from one place: the rock is shown as far out as the hole went. */
  radial: boolean;
}

/**
 * How deep every pixel of a panel is for a hole: the distance from its collar along
 * the hole (or straight from the collar, for a fan). A pixel behind the collar is NaN:
 * no hole shows it.
 */
export function depthOf(points: Float32Array, hole: Pick<Drilled, "collar" | "direction" | "radial">): Float32Array {
  const out = new Float32Array(points.length / 3);
  for (let at = 0; at < out.length; at++) {
    const d: Vec3 = [points[at * 3]! - hole.collar[0], points[at * 3 + 1]! - hole.collar[1], points[at * 3 + 2]! - hole.collar[2]];
    const along = d[0] * hole.direction[0] + d[1] * hole.direction[1] + d[2] * hole.direction[2];
    out[at] = along < 0 ? Number.NaN : hole.radial ? Math.hypot(d[0], d[1], d[2]) : along;
  }
  return out;
}

/**
 * The colours of a panel: all of the rock (`shown` null), or the rock only where one
 * of the holes has gone as deep as the pixel is, and `base` elsewhere.
 */
export function reveal(painted: Painted, base: RGB, shown: { depth: Float32Array; reached_m: number }[] | null): Uint8Array {
  const out = new Uint8Array(painted.full.length);
  const count = painted.width * painted.height;
  for (let at = 0; at < count; at++) {
    let open = painted.full[at * 4 + 3]! > 0;
    if (open && shown) {
      open = false;
      for (const hole of shown) {
        if (hole.depth[at]! <= hole.reached_m) {
          open = true;
          break;
        }
      }
    }
    if (open) out.set(painted.full.subarray(at * 4, at * 4 + 4), at * 4);
    else out.set([base[0], base[1], base[2], 255], at * 4);
  }
  return out;
}

/** The runs of rock along a hole, cut off at a depth (null: the whole hole). */
export function runsUpTo<T extends { from: number; to: number }>(runs: T[], upTo_m: number | null): T[] {
  if (upTo_m == null) return runs;
  return runs.filter((run) => run.from < upTo_m).map((run) => (run.to > upTo_m ? { ...run, to: upTo_m } : run));
}
