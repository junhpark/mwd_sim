// Scales, ticks and the arithmetic of zooming and panning. Pure functions.

import { scaleLinear } from "d3-scale";

export type Domain = readonly [number, number];

/** Map a value of `domain` to a pixel of `range` (either may run backwards). */
export function linear(domain: Domain, range: Domain): (value: number) => number {
  const span = domain[1] - domain[0];
  const scale = span === 0 ? 0 : (range[1] - range[0]) / span;
  return (value) => range[0] + (value - domain[0]) * scale;
}

/** The inverse of `linear`: a pixel of `range` back to a value of `domain`. */
export function invert(domain: Domain, range: Domain): (pixel: number) => number {
  return linear(range, domain);
}

/** Round tick values inside the domain, about `count` of them. */
export function ticks(domain: Domain, count: number): number[] {
  const low = Math.min(domain[0], domain[1]);
  const high = Math.max(domain[0], domain[1]);
  if (!Number.isFinite(low) || !Number.isFinite(high) || low === high) return [];
  return scaleLinear().domain([low, high]).ticks(Math.max(1, count));
}

/** A value domain with round ends that holds [min, max]; a flat one gets room. */
export function niceDomain(min: number, max: number, includeZero = false): Domain {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [0, 1];
  let low = includeZero ? Math.min(0, min) : min;
  let high = includeZero ? Math.max(0, max) : max;
  if (low === high) {
    const pad = Math.abs(low) > 0 ? Math.abs(low) * 0.1 : 1;
    low -= pad;
    high += pad;
  }
  const [a, b] = scaleLinear().domain([low, high]).nice(4).domain() as [number, number];
  return [a, b];
}

/** The shortest text for a tick, given the step between ticks. */
export function tickLabel(value: number, step: number): string {
  if (value === 0) return "0";
  const magnitude = Math.max(Math.abs(value), Math.abs(step));
  if (magnitude >= 1e6 || magnitude < 1e-3) return value.toExponential(1);
  const decimals = Math.max(0, Math.min(6, Math.ceil(-Math.log10(Math.abs(step)) - 1e-9)));
  return value.toFixed(decimals);
}

/** Keep a window inside its limits without changing its length (if it fits). */
export function clampDomain(domain: Domain, limits: Domain): Domain {
  const length = Math.min(domain[1] - domain[0], limits[1] - limits[0]);
  let start = domain[0];
  if (start < limits[0]) start = limits[0];
  if (start + length > limits[1]) start = limits[1] - length;
  return [start, start + length];
}

/** Zoom a window by `factor` (< 1 zooms in) keeping `anchor` where it is. */
export function zoomDomain(
  domain: Domain,
  anchor: number,
  factor: number,
  limits: Domain,
  minLength: number,
): Domain {
  const full = limits[1] - limits[0];
  const length = Math.min(full, Math.max(minLength, (domain[1] - domain[0]) * factor));
  const share = domain[1] === domain[0] ? 0.5 : (anchor - domain[0]) / (domain[1] - domain[0]);
  const start = anchor - share * length;
  return clampDomain([start, start + length], limits);
}

/** Move a window by `delta`, stopping at the limits. */
export function panDomain(domain: Domain, delta: number, limits: Domain): Domain {
  return clampDomain([domain[0] + delta, domain[1] + delta], limits);
}
