import { describe, expect, it } from "vitest";

import {
  extent,
  findInterval,
  hasValues,
  lowerBound,
  nearest,
  numbers,
  quantile,
  robustLimit,
  runs,
  texts,
  thin,
  toDisplay,
} from "./data";
import { bitsPresent, decodeQuality, hasBit } from "./quality";
import {
  clampDomain,
  invert,
  linear,
  niceDomain,
  panDomain,
  tickLabel,
  ticks,
  zoomDomain,
} from "./scale";

describe("scale", () => {
  it("maps values to pixels and back, also on a reversed range", () => {
    const y = linear([0, 15], [100, 700]);
    expect(y(0)).toBe(100);
    expect(y(15)).toBe(700);
    expect(y(7.5)).toBe(400);
    expect(invert([0, 15], [100, 700])(400)).toBe(7.5);
    const up = linear([0, 200], [300, 0]);
    expect(up(50)).toBe(225);
    expect(linear([3, 3], [0, 10])(3)).toBe(0);
  });

  it("gives round ticks inside the domain", () => {
    expect(ticks([0, 15], 6)).toEqual([0, 2, 4, 6, 8, 10, 12, 14]);
    expect(ticks([15, 0], 4)).toEqual([0, 5, 10, 15]);
    expect(ticks([1, 1], 5)).toEqual([]);
  });

  it("makes value domains with round ends", () => {
    expect(niceDomain(0.31, 1.94)).toEqual([0, 2]);
    expect(niceDomain(82, 118)).toEqual([80, 120]);
    expect(niceDomain(40, 90, true)).toEqual([0, 100]);
    const flat = niceDomain(90, 90);
    expect(flat[0]).toBeLessThan(90);
    expect(flat[1]).toBeGreaterThan(90);
    expect(niceDomain(Number.NaN, 1)).toEqual([0, 1]);
  });

  it("labels ticks with as many decimals as the step needs", () => {
    expect(tickLabel(2, 2)).toBe("2");
    expect(tickLabel(0.5, 0.5)).toBe("0.5");
    expect(tickLabel(0.25, 0.05)).toBe("0.25");
    expect(tickLabel(1200, 200)).toBe("1200");
    expect(tickLabel(0, 0.1)).toBe("0");
    expect(tickLabel(2_500_000, 500_000)).toBe("2.5e+6");
  });

  it("zooms around the anchor and stays inside the limits", () => {
    const zoomed = zoomDomain([0, 10], 2, 0.5, [0, 10], 0.1);
    expect(zoomed).toEqual([1, 6]); // the anchor keeps its share (20 %) of the window
    expect(zoomDomain([1, 6], 2, 4, [0, 10], 0.1)).toEqual([0, 10]);
    expect(zoomDomain([0, 10], 5, 1e-6, [0, 10], 0.5)).toEqual([4.75, 5.25]);
    expect(panDomain([1, 6], -3, [0, 10])).toEqual([0, 5]);
    expect(panDomain([1, 6], 30, [0, 10])).toEqual([5, 10]);
    expect(clampDomain([-5, 20], [0, 10])).toEqual([0, 10]);
  });
});

describe("columns", () => {
  it("reads numbers with blanks as NaN, never as zero", () => {
    const values = numbers([1.5, null, 0, "x", true]);
    expect(Array.from(values)).toEqual([1.5, Number.NaN, 0, Number.NaN, Number.NaN]);
    expect(Array.from(numbers(undefined, 2))).toEqual([Number.NaN, Number.NaN]);
    expect(texts(["DRILL", null, 3])).toEqual(["DRILL", "", "3"]);
    expect(hasValues([null, null])).toBe(false);
    expect(hasValues([null, 0])).toBe(true);
    expect(hasValues(undefined)).toBe(false);
  });

  it("converts to the display unit with the coefficients of the server", () => {
    const bar = toDisplay(numbers([15_000_000, null]), { unit: "bar", factor: 1e-5, offset: 0 });
    expect(bar[0]).toBeCloseTo(150);
    expect(Number.isNaN(bar[1]!)).toBe(true);
    const same = numbers([1, 2]);
    expect(toDisplay(same, { unit: "rpm", factor: 1, offset: 0 })).toBe(same);
    const shifted = toDisplay(numbers([300]), { unit: "x", factor: 2, offset: -1 });
    expect(shifted[0]).toBe(599);
  });

  it("finds the extent of the finite values", () => {
    expect(extent(numbers([3, null, -1]), numbers([8]))).toEqual([-1, 8]);
    expect(extent(numbers([null]))).toBeNull();
  });

  it("bounds a value axis by the 99th percentile, as the check plots do", () => {
    const values = new Float64Array(1000).fill(100);
    values[10] = 5000; // a spike
    values[20] = Number.NaN;
    expect(quantile(values, 0.99)).toBe(100);
    expect(robustLimit(values)).toBe(125);
    expect(quantile(numbers([1, 2, 3, 4]), 0.5)).toBe(2.5);
    expect(quantile(numbers([10, 2, 33]), 0)).toBe(2); // sorted as numbers, not as text
    expect(Number.isNaN(robustLimit(numbers([null])))).toBe(true);
    expect(robustLimit(numbers([0, 0]))).toBe(1);
  });

  it("finds the interval under a depth", () => {
    const from = numbers([0, 0.5, 1.0]);
    const to = numbers([0.5, 1.0, 1.5]);
    expect(findInterval(from, to, 0)).toBe(0);
    expect(findInterval(from, to, 0.5)).toBe(1);
    expect(findInterval(from, to, 1.49)).toBe(2);
    expect(findInterval(from, to, 1.5)).toBe(2); // the end of the hole
    expect(findInterval(from, to, 1.6)).toBe(-1);
    expect(findInterval(from, to, -0.1)).toBe(-1);
    expect(findInterval(from, to, Number.NaN)).toBe(-1);
    // A second pass over the same depth: the first pass is found.
    expect(findInterval(numbers([0, 0.5, 0]), numbers([0.5, 1, 0.5]), 0.2)).toBe(0);
  });

  it("finds the nearest sample and the lower bound", () => {
    const t = numbers([0, 0.1, 0.2, 0.3]);
    expect(nearest(t, 0.14)).toBe(1);
    expect(nearest(t, 0.16)).toBe(2);
    expect(nearest(t, -5)).toBe(0);
    expect(nearest(t, 99)).toBe(3);
    expect(nearest(numbers([]), 1)).toBe(-1);
    expect(lowerBound(t, 0.15)).toBe(2);
    expect(lowerBound(t, 0.1)).toBe(1);
    expect(lowerBound(t, 9)).toBe(4);
  });

  it("groups equal neighbours into runs", () => {
    expect(runs(["A", "A", "B", "A"])).toEqual([
      { value: "A", first: 0, last: 1 },
      { value: "B", first: 2, last: 2 },
      { value: "A", first: 3, last: 3 },
    ]);
    expect(runs(["A", "A", "A"], (i) => i === 2)).toHaveLength(2);
    expect(runs([])).toEqual([]);
  });

  it("thins a long series keeping the extremes of every pixel and the gaps", () => {
    const n = 1000;
    const positions = new Float64Array(n).map((_, i) => i / 100); // 10 units, 100 per unit
    const values = new Float64Array(n).map((_, i) => Math.sin(i / 7));
    values[500] = Number.NaN;
    values[123] = 50; // a spike must survive
    const kept = thin(positions, values, 0, n, (p) => Math.floor(p)); // 10 buckets
    expect(kept.length).toBeLessThanOrEqual(10 * 4 + 5);
    expect(kept).toContain(123);
    expect(kept).toContain(500);
    expect(kept[0]).toBe(0);
    expect(kept[kept.length - 1]).toBe(n - 1);
    expect([...kept].sort((a, b) => a - b)).toEqual(kept);
    // A short series is kept whole.
    expect(thin(positions, values, 0, 3, (p) => Math.floor(p * 100))).toEqual([0, 1, 2]);
  });
});

describe("quality flags", () => {
  const bits = [
    { bit: 4, name: "non_drilling", meaning: "비굴진" },
    { bit: 16, name: "saturated", meaning: "포화" },
    { bit: 1024, name: "position_uncertain", meaning: "위치 불확실" },
  ];
  it("decodes the bits of a value", () => {
    expect(decodeQuality(20, bits).map((b) => b.name)).toEqual(["non_drilling", "saturated"]);
    expect(decodeQuality(1024, bits).map((b) => b.name)).toEqual(["position_uncertain"]);
    expect(decodeQuality(0, bits)).toEqual([]);
    expect(decodeQuality(null, bits)).toEqual([]);
    expect(decodeQuality(8, bits)).toEqual([]); // a bit that the table does not know
    expect(hasBit(20, 16)).toBe(true);
    expect(hasBit(20, 8)).toBe(false);
  });
  it("lists the bits that occur in a column", () => {
    const present = bitsPresent(numbers([0, 4, null, 1028]), bits);
    expect(present.map((b) => b.bit)).toEqual([4, 1024]);
  });
});
