// The geometry of a needle gauge (docs/PHASE5.md, design 5). Pure. The scale, its
// bands and the unit coefficients come from the server (report/console.py); this
// only places them on an arc.

import type { Schemas } from "../api/client";

export type GaugeInfo = Schemas["Gauge"];

/** The scale sweeps this far to either side of straight up, degrees. */
export const SWEEP_DEG = 120;

/** Where a value is on the scale, 0 at its start and 1 at its end; values outside stop at the ends. */
export function share(value: number, min: number, max: number): number {
  if (!(max > min)) return 0;
  return Math.min(1, Math.max(0, (value - min) / (max - min)));
}

/** The angle of a value from straight up, clockwise, degrees. */
export function angleOf(value: number, min: number, max: number): number {
  return (share(value, min, max) * 2 - 1) * SWEEP_DEG;
}

/** The point on a circle around (cx, cy) at an angle from straight up, clockwise. */
export function pointAt(cx: number, cy: number, radius: number, angleDeg: number): [number, number] {
  const angle = (angleDeg * Math.PI) / 180;
  return [cx + radius * Math.sin(angle), cy - radius * Math.cos(angle)];
}

/** The SVG path of an arc between two angles (clockwise from `fromDeg` to `toDeg`). */
export function arcPath(cx: number, cy: number, radius: number, fromDeg: number, toDeg: number): string {
  const [x0, y0] = pointAt(cx, cy, radius, fromDeg);
  const [x1, y1] = pointAt(cx, cy, radius, toDeg);
  const large = toDeg - fromDeg > 180 ? 1 : 0;
  const f = (value: number) => value.toFixed(2);
  return `M ${f(x0)} ${f(y0)} A ${f(radius)} ${f(radius)} 0 ${large} 1 ${f(x1)} ${f(y1)}`;
}

/** A stored value in the unit of the gauge (the server's coefficients). */
export function shownValue(gauge: Pick<GaugeInfo, "factor" | "offset">, stored: number | null | undefined): number | null {
  return stored == null || !Number.isFinite(stored) ? null : stored * gauge.factor + gauge.offset;
}

/** Decimals of the number under the needle: the same for every value of one scale. */
export function decimalsOf(max: number): number {
  return max >= 100 ? 0 : max >= 10 ? 1 : 2;
}

/** The band of the scale that a value is in ("normal" where the scale has no bands). */
export function bandOf(gauge: Pick<GaugeInfo, "bands">, value: number): string {
  for (const band of gauge.bands) if (value >= band.low && value <= band.high) return band.kind;
  return "normal";
}
