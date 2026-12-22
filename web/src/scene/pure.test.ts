import { describe, expect, it } from "vitest";

import { hexToRgb, ramp, rgbToHex, slotColor, valueColor } from "./colors";
import { boundsOf, disc, holeLine, pickLine, planeInBox, pointAtDepth } from "./geometry";
import {
  fieldArray,
  type Grid,
  gridBox,
  gridOf,
  layerAt,
  layerCoordinate,
  paintSection,
  sectionCorners,
  sectionValues,
  toScene,
} from "./grid";

const GRID: Grid = { origin: [10, 20, 0], cell: [1, 2, 0.5], shape: [4, 3, 2] };

/** A field whose value names its cell: 100 i + 10 j + k. */
function cellField(shape: [number, number, number]): Float32Array {
  const out = new Float32Array(shape[0] * shape[1] * shape[2]);
  for (let i = 0; i < shape[0]; i++)
    for (let j = 0; j < shape[1]; j++)
      for (let k = 0; k < shape[2]; k++) out[(i * shape[1] + j) * shape[2] + k] = 100 * i + 10 * j + k;
  return out;
}

describe("colours", () => {
  it("reads and writes hex colours", () => {
    expect(hexToRgb("#257de0")).toEqual([37, 125, 224]);
    expect(hexToRgb("#fff")).toEqual([255, 255, 255]);
    expect(rgbToHex([37, 125, 224])).toBe("#257de0");
  });

  it("interpolates a ramp between its stops and holds the ends", () => {
    const of = ramp(["#000000", "#808080", "#ffffff"]);
    expect(of(0)).toEqual([0, 0, 0]);
    expect(of(0.5)).toEqual([128, 128, 128]);
    expect(of(0.25)).toEqual([64, 64, 64]);
    expect(of(7)).toEqual([255, 255, 255]);
    expect(of(Number.NaN)).toEqual([0, 0, 0]);
    const color = valueColor(of, [10, 20]);
    expect(color(15)).toEqual([128, 128, 128]);
    expect(color(-3)).toEqual([0, 0, 0]);
    expect(valueColor(of, [5, 5])(5)).toEqual([128, 128, 128]);
  });

  it("gives a category the slot of its number", () => {
    const of = slotColor(["#ff0000", "#00ff00"]);
    expect(of(0)).toEqual([255, 0, 0]);
    expect(of(3)).toEqual([0, 255, 0]);
  });
});

describe("grid", () => {
  it("reads the grid of an answer and refuses an answer without one", () => {
    expect(gridOf({ origin_m: [10, 20, 0], cell_m: [1, 2, 0.5], shape: [4, 3, 2] })).toEqual(GRID);
    expect(gridOf({ origin_m: null })).toBeNull();
    expect(gridOf(null)).toBeNull();
    expect(gridBox(GRID)).toEqual([
      [10, 20, 0],
      [14, 26, 1],
    ]);
  });

  it("maps ENU to the scene with north into the screen", () => {
    expect(toScene([1, 2, 3])).toEqual([1, 3, -2]);
  });

  it("finds the layer of a coordinate and its middle", () => {
    expect(layerAt(GRID, 0, 12.4)).toBe(2);
    expect(layerAt(GRID, 1, 19)).toBe(0);
    expect(layerAt(GRID, 2, 99)).toBe(1);
    expect(layerCoordinate(GRID, 1, 1)).toBe(23);
    expect(layerCoordinate(GRID, 2, 0)).toBe(0.25);
  });

  it("cuts sections in the order of their pictures", () => {
    const field = cellField(GRID.shape);
    // Normal to east at i = 2: columns run north, rows run up.
    const east = sectionValues(field, GRID.shape, 0, 2);
    expect([east.width, east.height]).toEqual([3, 2]);
    expect([...east.values]).toEqual([200, 210, 220, 201, 211, 221]);
    // Normal to north at j = 1: columns run east, rows run up.
    const north = sectionValues(field, GRID.shape, 1, 1);
    expect([north.width, north.height]).toEqual([4, 2]);
    expect([...north.values]).toEqual([10, 110, 210, 310, 11, 111, 211, 311]);
    // Normal to up at k = 1: columns run east, rows run north.
    const up = sectionValues(field, GRID.shape, 2, 1);
    expect([up.width, up.height]).toEqual([4, 3]);
    expect([...up.values.slice(0, 5)]).toEqual([1, 101, 201, 301, 11]);
  });

  it("places the corners of a section to match its picture", () => {
    expect(sectionCorners(GRID, 0, 2)).toEqual([
      [12.5, 20, 0],
      [12.5, 26, 0],
      [12.5, 26, 1],
      [12.5, 20, 1],
    ]);
    expect(sectionCorners(GRID, 2, 0)[2]).toEqual([14, 26, 0.25]);
  });

  it("paints values and void cells", () => {
    const rgba = paintSection(
      new Float32Array([0, 1, 1]),
      (v) => (v ? [10, 20, 30] : [1, 2, 3]),
      new Float32Array([0, 0, 1]),
      [200, 200, 200],
    );
    expect([...rgba]).toEqual([1, 2, 3, 255, 10, 20, 30, 255, 200, 200, 200, 255]);
  });

  it("reads the bytes of a field by its type", () => {
    expect([...(fieldArray(new Uint8Array([1, 2]).buffer, "uint8") as Uint8Array)]).toEqual([1, 2]);
    const floats = fieldArray(new Float32Array([1.5]).buffer, "float32");
    expect(floats[0]).toBe(1.5);
  });
});

describe("shapes", () => {
  it("cuts a box with a horizontal and with an oblique plane", () => {
    const flat = planeInBox([0, 0, 0.5], [0, 0, 1], [0, 0, 0], [2, 1, 1]);
    expect(flat).toHaveLength(4);
    expect(flat.every((p) => Math.abs(p[2] - 0.5) < 1e-12)).toBe(true);
    expect(boundsOf(flat)).toEqual([
      [0, 0, 0.5],
      [2, 1, 0.5],
    ]);
    // x + y + z = 1.5 cuts the unit cube in a hexagon.
    const hexagon = planeInBox([0.5, 0.5, 0.5], [1, 1, 1], [0, 0, 0], [1, 1, 1]);
    expect(hexagon).toHaveLength(6);
    for (const p of hexagon) expect(p[0] + p[1] + p[2]).toBeCloseTo(1.5, 12);
    // Through a corner of the cube and two opposite edges: a triangle, no repeats.
    const corner = planeInBox([0, 0, 0], [1, 1, -1], [0, 0, 0], [1, 1, 1]);
    expect(corner).toHaveLength(3);
    expect(planeInBox([5, 5, 5], [0, 0, 1], [0, 0, 0], [1, 1, 1])).toEqual([]);
  });

  it("draws a disc around its normal", () => {
    const ring = disc([1, 2, 3], [0, 0, 2], 0.5, 8);
    expect(ring).toHaveLength(8);
    for (const p of ring) {
      expect(p[2]).toBeCloseTo(3, 12);
      expect(Math.hypot(p[0] - 1, p[1] - 2)).toBeCloseTo(0.5, 12);
    }
  });

  it("builds the line of a hole and finds the bit on it", () => {
    const line = holeLine({
      hole_id: "H1",
      collar_m: [0, 0, 10],
      md_m: [0.5, 1.5, 2.5],
      points_m: [
        [0, 0, 0],
        [0, 0, 0],
        [9.5, 8.5, 7.5],
      ],
      values: [3, null, 5],
    })!;
    expect(line.points).toHaveLength(4);
    expect(line.md).toEqual([0, 0.5, 1.5, 2.5]);
    expect(line.values[0]).toBe(3);
    expect(Number.isNaN(line.values[2]!)).toBe(true);
    expect(pointAtDepth(line, 1.0)).toEqual([0, 0, 9]);
    expect(pointAtDepth(line, -1)).toEqual([0, 0, 10]);
    expect(pointAtDepth(line, 99)).toEqual([0, 0, 7.5]);
    expect(holeLine({ hole_id: "H2", md_m: [0.5], points_m: null })).toBeNull();
  });

  it("picks the nearest line on the screen within the tolerance", () => {
    const lines = [
      { id: "a", xy: [0, 0, 100, 0] },
      { id: "b", xy: [0, 10, 100, 10, 100, 50] },
      { id: "off", xy: [Number.NaN, Number.NaN, 5, 5] },
    ];
    expect(pickLine(lines, 50, 3, 6)).toBe("a");
    expect(pickLine(lines, 50, 8, 6)).toBe("b");
    expect(pickLine(lines, 104, 40, 6)).toBe("b");
    expect(pickLine(lines, 50, 30, 6)).toBeNull();
    expect(pickLine([], 0, 0, 6)).toBeNull();
  });
});
