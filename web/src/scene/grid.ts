// The rock grid of the 3D view: where a section lies and what it shows. Pure
// functions over the arrays that the server sends (C order over [east, north, up]).

import type { RGB } from "./colors";

export type Vec3 = [number, number, number];

/** Axis that a section is normal to: 0 east, 1 north, 2 up. */
export type SectionAxis = 0 | 1 | 2;

export interface Grid {
  origin: Vec3; // ENU position of the low corner of cell [0, 0, 0], m
  cell: Vec3; // m
  shape: [number, number, number]; // cells along east, north, up
}

interface GridLike {
  origin_m?: number[] | null;
  cell_m?: number[] | null;
  shape?: number[] | null;
}

export function gridOf(info: GridLike | null | undefined): Grid | null {
  const { origin_m: origin, cell_m: cell, shape } = info ?? {};
  if (!origin || !cell || !shape || origin.length < 3 || cell.length < 3 || shape.length < 3) {
    return null;
  }
  return {
    origin: [origin[0]!, origin[1]!, origin[2]!],
    cell: [cell[0]!, cell[1]!, cell[2]!],
    shape: [shape[0]!, shape[1]!, shape[2]!],
  };
}

/** Low and high corner of the grid, ENU. */
export function gridBox(grid: Grid): [Vec3, Vec3] {
  const high = grid.origin.map((v, k) => v + grid.cell[k]! * grid.shape[k]!) as Vec3;
  return [[...grid.origin], high];
}

/** ENU to the axes of the scene: east -> x, up -> y, north -> -z. */
export function toScene([e, n, u]: Vec3 | number[]): Vec3 {
  return [e!, u!, -n!];
}

/** Index of the layer of cells that holds a coordinate, kept inside the grid. */
export function layerAt(grid: Grid, axis: SectionAxis, coordinate: number): number {
  const index = Math.floor((coordinate - grid.origin[axis]) / grid.cell[axis]);
  return Math.min(grid.shape[axis] - 1, Math.max(0, index));
}

/** Coordinate of the middle of a layer of cells. */
export function layerCoordinate(grid: Grid, axis: SectionAxis, index: number): number {
  return grid.origin[axis] + (index + 0.5) * grid.cell[axis];
}

/** The two axes that span a section, in the order of its picture (across, along). */
export function sectionAxes(axis: SectionAxis): [SectionAxis, SectionAxis] {
  return axis === 0 ? [1, 2] : axis === 1 ? [0, 2] : [0, 1];
}

/**
 * Corners of a section in ENU, in the order of the picture corners
 * (0,0), (1,0), (1,1), (0,1).
 */
export function sectionCorners(grid: Grid, axis: SectionAxis, index: number): Vec3[] {
  const [a, b] = sectionAxes(axis);
  const [low, high] = gridBox(grid);
  const at = layerCoordinate(grid, axis, index);
  return [
    [0, 0],
    [1, 0],
    [1, 1],
    [0, 1],
  ].map(([u, v]) => {
    const point: Vec3 = [0, 0, 0];
    point[axis] = at;
    point[a] = u ? high[a] : low[a];
    point[b] = v ? high[b] : low[b];
    return point;
  });
}

/** Values of one layer of a field: row `v` (second axis), column `u` (first axis). */
export function sectionValues(
  data: ArrayLike<number>,
  shape: [number, number, number],
  axis: SectionAxis,
  index: number,
): { width: number; height: number; values: Float32Array } {
  const [a, b] = sectionAxes(axis);
  const width = shape[a];
  const height = shape[b];
  const values = new Float32Array(width * height);
  const strides = [shape[1] * shape[2], shape[2], 1];
  const base = index * strides[axis]!;
  for (let v = 0; v < height; v++) {
    for (let u = 0; u < width; u++) {
      values[v * width + u] = data[base + u * strides[a]! + v * strides[b]!]!;
    }
  }
  return { width, height, values };
}

/** RGBA bytes of a section: every value in its colour, void cells in theirs. */
export function paintSection(
  values: Float32Array,
  colorOf: (value: number) => RGB,
  voids?: Float32Array | null,
  voidColor: RGB = [255, 255, 255],
): Uint8Array {
  const out = new Uint8Array(values.length * 4);
  for (let i = 0; i < values.length; i++) {
    const color = voids && voids[i]! > 0 ? voidColor : colorOf(values[i]!);
    out[i * 4] = color[0];
    out[i * 4 + 1] = color[1];
    out[i * 4 + 2] = color[2];
    out[i * 4 + 3] = 255;
  }
  return out;
}

/** A field of the grid as numbers, from the bytes that the server sends. */
export function fieldArray(bytes: ArrayBuffer, dtype: string): ArrayLike<number> {
  return dtype === "float32" ? new Float32Array(bytes) : new Uint8Array(bytes);
}
