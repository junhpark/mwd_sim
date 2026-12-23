// The site as the drill screen draws it (docs/PHASE5.md, design 4): the rock is cut
// along a plane through the axis of the hole, so that the inside of the hole shows.
// Pure: the description of the site in, flat shapes of ENU out.

import type { Schemas } from "../api/client";
import { groundOf, type PoseHole, type Vec3 } from "../rig/pose";

type Site = Schemas["Site"];
type Rig = Schemas["Rig"];

/** The cut: a plane through the axis of a hole, and the axes to draw on it. */
export interface Cut {
  point: Vec3; // the collar
  normal: Vec3; // out of the rock that stays, towards the side that is taken away
  right: Vec3; // in the plane and level: to the right for one who looks at the cut
  up: Vec3; // in the plane, square to `right`
}

export type Surface = "cut" | "ground" | "glass" | "floor" | "wall" | "face" | "end";

/** A flat piece of the site: its corners in order, and what it is. */
export interface Panel {
  surface: Surface;
  corners: Vec3[];
}

const UP: Vec3 = [0, 0, 1];
const add = (a: Vec3, b: Vec3): Vec3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const times = (a: Vec3, k: number): Vec3 => [a[0] * k, a[1] * k, a[2] * k];
const dot = (a: Vec3, b: Vec3): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: Vec3, b: Vec3): Vec3 => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
];
const vec = (values: number[]): Vec3 => [values[0]!, values[1]!, values[2]!];

function unit(a: Vec3, fallback: Vec3): Vec3 {
  const length = Math.hypot(a[0], a[1], a[2]);
  return length > 1e-9 ? times(a, 1 / length) : fallback;
}

const ON_PLANE_M = 0.05; // a collar this close to the cut is on it
const ALONG_PLANE = 0.03; // and a direction that leaves it by no more than this
export const GROUND_MARGIN_M = 2; // of drawn ground around the block

/**
 * The plane that a hole is cut along. It holds the axis of the hole; the side that
 * is taken away is the right of the carrier at a bench and a face, and the side of
 * the carrier at a fan (whose plane is the cut).
 */
export function cutOf(site: Site, hole: PoseHole): Cut {
  const ground = groundOf(site);
  const direction = unit(vec(hole.direction), [0, 0, -1]);
  const towards = site.kind === "fan" ? times(ground.forward, -1) : cross(ground.forward, UP);
  const flat = sub(towards, times(direction, dot(towards, direction)));
  const normal = unit(flat, towards);
  const right = unit(cross(UP, normal), ground.forward);
  return { point: vec(hole.collar_m), normal, right, up: cross(normal, right) };
}

/** Is a hole on the plane of the cut? */
export function onCut(cut: Cut, hole: PoseHole): boolean {
  const off = dot(sub(vec(hole.collar_m), cut.point), cut.normal);
  return Math.abs(off) <= ON_PLANE_M && Math.abs(dot(unit(vec(hole.direction), [0, 0, -1]), cut.normal)) <= ALONG_PLANE;
}

function corners(site: Site): Vec3[] {
  const low = vec(site.bounds.origin_m);
  const size = vec(site.bounds.size_m);
  const out: Vec3[] = [];
  for (let k = 0; k < 8; k++) {
    out.push([low[0] + (k & 1 ? size[0] : 0), low[1] + (k & 2 ? size[1] : 0), low[2] + (k & 4 ? size[2] : 0)]);
  }
  return out;
}

function span(points: Vec3[], origin: Vec3, axis: Vec3): [number, number] {
  const values = points.map((point) => dot(sub(point, origin), axis));
  return [Math.min(...values), Math.max(...values)];
}

/** A rectangle from an origin: `u` from a to b, `v` from c to d. */
function quad(surface: Surface, origin: Vec3, u: Vec3, [a, b]: [number, number], v: Vec3, [c, d]: [number, number]): Panel {
  const at = (s: number, t: number) => add(origin, add(times(u, s), times(v, t)));
  return { surface, corners: [at(a, c), at(b, c), at(b, d), at(a, d)] };
}

function bench(site: Site, rig: Rig, cut: Cut): Panel[] {
  const block = corners(site);
  const reach = rig.display.body_m[0]! + GROUND_MARGIN_M; // the carrier stands beside the outer holes
  const [left, right] = span(block, cut.point, cut.right);
  const across: [number, number] = [left - reach, right + reach];
  const [behind] = span(block, cut.point, cut.normal);
  const low = site.bounds.origin_m[2]!;
  const top = site.geometry.top_z_m ?? low + site.bounds.size_m[2]!;
  const level: Vec3 = [cut.point[0], cut.point[1], top];
  const face = site.geometry.face ? dot(sub(vec(site.geometry.face.point_m), cut.point), cut.normal) : 4;
  return [
    quad("cut", level, cut.right, across, UP, [low - top, 0]),
    quad("ground", level, cut.right, across, cut.normal, [behind - GROUND_MARGIN_M, 0]),
    // The bench before the cut is taken away; its top stays as a sheet that the
    // carrier stands on and that the cut shows through.
    quad("glass", level, cut.right, across, cut.normal, [0, Math.max(face, 2)]),
  ];
}

function opening(site: Site) {
  const ground = groundOf(site);
  const geometry = site.geometry;
  const half = (geometry.width_m ?? 4) / 2;
  const floor = geometry.floor_z_m;
  const roof = geometry.roof_z_m ?? floor + 3.5;
  const length = geometry.length_m ?? 14;
  const block = corners(site);
  const low = Math.min(site.bounds.origin_m[2]!, floor - 1);
  const high = Math.max(site.bounds.origin_m[2]! + site.bounds.size_m[2]!, roof + 1.5);
  // On the centre line, at the height 0 of ENU: heights below are those of ENU.
  const origin: Vec3 = [ground.centre[0], ground.centre[1], 0];
  return { ground, half, floor, roof, length, block, low, high, origin };
}

function drift(site: Site, cut: Cut): Panel[] {
  const { ground, half, floor, roof, length, block, low, high, origin } = opening(site);
  const { forward, left } = ground;
  // The cut is at a place across the drift; the rock on its left stays.
  const at = dot(sub(cut.point, origin), left);
  const here = add(origin, times(left, at));
  const [, ahead] = span(block, origin, forward);
  const back: [number, number] = [-length, 0];
  return [
    quad("cut", here, forward, [0, Math.max(ahead, 1)], UP, [low, high]),
    quad("cut", here, forward, back, UP, [roof, high]),
    quad("cut", here, forward, back, UP, [low, floor]),
    quad("floor", add(origin, [0, 0, floor]), forward, back, left, [-half, half]),
    quad("wall", add(origin, times(left, half)), forward, back, UP, [floor, roof]),
    quad("face", origin, left, [at, half], UP, [floor, roof]),
    quad("wall", add(origin, [0, 0, roof]), forward, back, left, [at, half]),
  ];
}

function fan(site: Site): Panel[] {
  const { ground, half, floor, roof, length, block, low, high, origin } = opening(site);
  const { forward, left } = ground;
  const [west, east] = span(block, origin, left);
  const beyond: [number, number] = [0, length / 2];
  return [
    // The rock around the drift, on the plane of the fan.
    quad("cut", origin, left, [west, -half], UP, [low, high]),
    quad("cut", origin, left, [half, east], UP, [low, high]),
    quad("cut", origin, left, [-half, half], UP, [roof, high]),
    quad("cut", origin, left, [-half, half], UP, [low, floor]),
    // The drift: open before the plane, and going on behind it.
    quad("floor", add(origin, [0, 0, floor]), forward, [-length / 2, length / 2], left, [-half, half]),
    quad("wall", add(origin, times(left, half)), forward, beyond, UP, [floor, roof]),
    quad("wall", add(origin, times(left, -half)), forward, beyond, UP, [floor, roof]),
    quad("wall", add(origin, [0, 0, roof]), forward, beyond, left, [-half, half]),
    quad("end", add(origin, times(forward, length / 2)), left, [-half, half], UP, [floor, roof]),
  ];
}

/** The flat pieces of a site, cut for a hole. */
export function sitePanels(site: Site, rig: Rig, cut: Cut): Panel[] {
  if (site.kind === "bench") return bench(site, rig, cut);
  return site.kind === "fan" ? fan(site) : drift(site, cut);
}

/**
 * A hole on the cut, as a strip from the collar to a depth: its four corners, lifted
 * off the cut by `lift` so that it is drawn over it.
 */
export function holeStrip(cut: Cut, hole: PoseHole, depth_m: number, width_m: number, lift = 0.01): Vec3[] {
  const direction = unit(vec(hole.direction), [0, 0, -1]);
  const side = unit(cross(cut.normal, direction), cut.right);
  const collar = add(vec(hole.collar_m), times(cut.normal, lift));
  const toe = add(collar, times(direction, depth_m));
  const half = times(side, width_m / 2);
  return [sub(collar, half), add(collar, half), add(toe, half), sub(toe, half)];
}
