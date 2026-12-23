// The pose of a rig at a hole (docs/PHASE5.md, design 4): a pure function of the
// site, the rig, the hole, the depth of the bit and the operating state.
//
// The picture follows the state; it does not make time. Nothing of a pose is shown
// as a number, and nothing is computed from it: the depth, the state and the rod
// count come from the server, and the sizes of the rig are drawing values.
//
// Coordinates are east-north-up in metres. Along a hole, s is the distance from
// the collar into the rock (negative: outside the rock).

import type { Schemas } from "../api/client";

export type Vec3 = [number, number, number];
export type RigKind = "surface" | "jumbo" | "longhole";

type Site = Schemas["Site"];
type Rig = Schemas["Rig"];

export interface PoseHole {
  collar_m: number[];
  direction: number[];
  length_m: number;
}

export interface PoseInput {
  site: Site;
  rig: Rig;
  hole: PoseHole;
  /** Reading of the depth sensor; null before the hole starts. */
  md_m: number | null;
  state: string;
  /** Rod count of the logger. Without it the count follows from the depth. */
  rods?: number | null;
  /** Time of the simulation since the state began; null: the state is taken as settled. */
  stateAge_s?: number | null;
  /** States that light the warning lamp (from the server). */
  warningStates?: readonly string[];
}

export interface Boom {
  pivot: Vec3; // on the carrier
  mount: Vec3; // on the feed
  swing_deg: number; // to the left of the carrier, about the vertical
  lift_deg: number; // above the horizontal
  extension_m: number; // of the telescope
  reachable: boolean; // false: no place of the carrier brings the feed to this hole
}

export interface Pose {
  state: string;
  /** The feed: a beam along the hole, ending a little before the rock. */
  feed: { front: Vec3; back: Vec3; direction: Vec3; side: Vec3; length_m: number };
  /** Tilt of the feed above the horizontal and its turn to the left of the carrier. */
  feedTilt_deg: number;
  feedSwing_deg: number;
  /** The rotary head or drifter, and how far it is from the rear end of its travel. */
  head: { at: Vec3; s_m: number; travel_m: number };
  /** Where the bit is drawn: at the depth of the sensor while the hole is drilled. */
  bit: Vec3;
  bit_s_m: number;
  rods: number;
  /** The rod string from its top to the bit, with the connections between rods. */
  string: { top: Vec3; top_s_m: number; joints_s_m: number[]; joints: Vec3[] };
  /** A rod that is being added: where it goes and how far it has come (0 to 1). */
  adding: { from: Vec3; to: Vec3; progress: number } | null;
  /** The carrier: a point on the ground under its front, and its heading. */
  body: { origin: Vec3; forward: Vec3; left: Vec3; moved_m: number };
  boom: Boom | null;
  rotating: boolean;
  hammering: boolean;
  flushing: boolean;
  warning: boolean;
  pulled: boolean; // the rods are out of the hole
}

/** What a boom can do, by kind of rig. Drawing values, not those of any machine. */
export interface Reach {
  boom_m: number;
  extension_m: number;
  swing_deg: number; // to either side
  lift_deg: [number, number];
  pivotHeight_m: number;
}

export const REACH: Record<"jumbo" | "longhole", Omit<Reach, "boom_m">> = {
  jumbo: { extension_m: 1.5, swing_deg: 40, lift_deg: [-30, 45], pivotHeight_m: 1.5 },
  longhole: { extension_m: 1.0, swing_deg: 75, lift_deg: [-35, 65], pivotHeight_m: 1.5 },
};

export const GAP_M = 0.3; // between the front of the feed and the rock
export const CHUCK_M = 0.35; // from the top of the string to the middle of the head
export const STANDOFF_M = 0.1; // of the bit before the rock, when no depth is read
export const MAST_OFFSET_M = 0.9; // from the front of a surface rig to its mast
export const MOUNT_FRACTION = 0.5; // where along the feed the boom holds it
export const MOUNT_DROP_M = 0.55; // of that point from the string, on the side of the beam
export const HEAD_ROOM_M = 0.6; // the head stays this far from the rear end of the feed
export const JAM_BACKOFF_M = 0.15; // how far the picture pulls back while a jam is cleared
const RETRACT_SHARE = 0.4; // of a rod change: the head runs back
const ADD_SHARE = 0.3; // then the new rod comes in
const JOINT_TOLERANCE_M = 1e-3;
const LATERAL_STEP_M = 0.05;

export const DEFAULT_WARNING_STATES = ["LIMIT", "ANTI_JAM", "FAULT"] as const;
const ROTATING = new Set(["COLLAR", "DRILL", "LIMIT", "REENTRY", "REAM"]);
const HAMMERING = new Set(["COLLAR", "DRILL", "LIMIT"]);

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
const norm = (a: Vec3): number => Math.hypot(a[0], a[1], a[2]);
const along = (from: Vec3, direction: Vec3, distance: number): Vec3 => add(from, times(direction, distance));
const deg = (radians: number): number => (radians * 180) / Math.PI;
const rad = (degrees: number): number => (degrees * Math.PI) / 180;
const clamp = (value: number, low: number, high: number): number => Math.min(high, Math.max(low, value));
const vec = (values: number[] | undefined | null, fallback: Vec3): Vec3 =>
  values && values.length >= 3 ? [values[0]!, values[1]!, values[2]!] : fallback;

function unit(a: Vec3, fallback: Vec3): Vec3 {
  const length = norm(a);
  return length > 1e-9 ? times(a, 1 / length) : fallback;
}

/** The part of `a` that is square to the unit vector `d`, as a unit vector. */
function square(a: Vec3, d: Vec3, fallback: Vec3): Vec3 {
  return unit(sub(a, times(d, dot(a, d))), fallback);
}

/**
 * The rod count from the depth alone: one more for every connection depth that the
 * bit has passed. While a rod is changed the new one does not count yet; it does
 * from the moment the change is over.
 */
export function rodsAt(md_m: number | null, first_m: number | null, rod_m: number | null, state: string): number {
  if (md_m === null || first_m === null || rod_m === null || rod_m <= 0) return 1;
  const past = md_m - first_m + JOINT_TOLERANCE_M;
  const passed = past < 0 ? 0 : 1 + Math.floor(past / rod_m);
  return Math.max(1, 1 + passed - (state === "ROD_CHANGE" ? 1 : 0));
}

/** Length of a string of `rods` rods; a rig without rods drills with one of the stroke's length. */
export function stringLength(rods: number, rig: Rig): number {
  const rod = rig.rod_length_m ?? null;
  if (rod === null) return rig.display.stroke_m;
  return (rig.first_rod_length_m ?? rod) + (rods - 1) * rod;
}

/** The ground that the carrier stands on, and the way it faces. */
export interface Ground {
  centre: Vec3; // on the ground, on the centre line
  forward: Vec3;
  left: Vec3;
}

export function groundOf(site: Site): Ground {
  const geometry = site.geometry;
  if (site.kind === "bench") {
    // Along the free face, with the holes still to drill ahead.
    const normal = vec(geometry.face?.normal, [0, -1, 0]);
    const forward = unit(cross(UP, normal), [1, 0, 0]);
    const top = geometry.top_z_m ?? site.bounds.origin_m[2]! + site.bounds.size_m[2]!;
    return { centre: [0, 0, top], forward, left: cross(UP, forward) };
  }
  const forward = unit(vec(geometry.axis, [1, 0, 0]), [1, 0, 0]);
  const centre = vec(geometry.centre_m, vec(site.bounds.origin_m, [0, 0, 0]));
  return { centre: [centre[0], centre[1], geometry.floor_z_m ?? centre[2]], forward, left: cross(UP, forward) };
}

/** Where the feed lies for a hole: its ends, and the side of the axis that the beam is on. */
export function feedOf(rig: Rig, ground: Ground, hole: PoseHole): Pose["feed"] {
  const direction = unit(vec(hole.direction, [0, 0, -1]), [0, 0, -1]);
  const collar = vec(hole.collar_m, [0, 0, 0]);
  const front = along(collar, direction, -GAP_M);
  const length_m = rig.display.feed_length_m;
  // The beam is behind the string as seen from the work: towards the carrier on a
  // surface rig, below the string on a boom (beside it, where the hole is vertical).
  const back = times(ground.forward, -1);
  const side =
    rig.kind === "surface" ? square(back, direction, times(UP, -1)) : square(times(UP, -1), direction, back);
  return { front, back: along(front, direction, -length_m), direction, side, length_m };
}

/** The distances forward of the pivot at which a boom holds a point that is `left` and `up` of it. */
export function forwardRange(left_m: number, up_m: number, reach: Reach): [number, number] | null {
  const q = left_m * left_m + up_m * up_m;
  const far = (reach.boom_m + reach.extension_m) ** 2 - q;
  if (far < 0) return null;
  const lift = up_m >= 0 ? reach.lift_deg[1] : -reach.lift_deg[0];
  const flat = Math.abs(up_m) / Math.tan(rad(lift)); // least distance on the ground
  const low = Math.max(
    Math.sqrt(Math.max(reach.boom_m ** 2 - q, 0)),
    Math.abs(left_m) / Math.tan(rad(reach.swing_deg)),
    Math.sqrt(Math.max(flat * flat - left_m * left_m, 0)),
  );
  const high = Math.sqrt(far);
  return low <= high ? [low, high] : null;
}

function reachOf(rig: Rig): Reach | null {
  if (rig.kind !== "jumbo" && rig.kind !== "longhole") return null;
  return { ...REACH[rig.kind], boom_m: rig.display.boom_length_m };
}

interface Mount {
  at: Vec3;
  forward_m: number; // of the mount, from the centre of the ground
  left_m: number;
  up_m: number; // above the pivot
}

function mountOf(rig: Rig, ground: Ground, reach: Reach, hole: PoseHole): Mount {
  const feed = feedOf(rig, ground, hole);
  const onAxis = along(feed.front, feed.direction, -MOUNT_FRACTION * feed.length_m);
  const at = along(onAxis, feed.side, MOUNT_DROP_M);
  const from = sub(at, ground.centre);
  return { at, forward_m: dot(from, ground.forward), left_m: dot(from, ground.left), up_m: from[2] - reach.pivotHeight_m };
}

/**
 * Where the carrier of a boom rig waits: one place from which the boom reaches every
 * hole of the site, if there is one. Measured forward along the centre line.
 */
export function parkOf(site: Site, rig: Rig): number {
  const reach = reachOf(rig);
  if (!reach) return 0;
  const ground = groundOf(site);
  let low = -Infinity;
  let high = Infinity;
  let wanted = 0;
  let count = 0;
  for (const hole of site.holes) {
    const mount = mountOf(rig, ground, reach, hole);
    const range = forwardRange(mount.left_m, mount.up_m, reach);
    if (!range) continue;
    low = Math.max(low, mount.forward_m - range[1]);
    high = Math.min(high, mount.forward_m - range[0]);
    wanted += mount.forward_m - (range[0] + range[1]) / 2;
    count += 1;
  }
  if (count === 0) return -(reach.boom_m + reach.extension_m / 2);
  wanted /= count;
  return low <= high ? clamp(wanted, low, high) : wanted;
}

interface Placed {
  body: Pose["body"];
  boom: Boom | null;
}

function place(site: Site, rig: Rig, ground: Ground, hole: PoseHole): Placed {
  const reach = reachOf(rig);
  if (!reach) {
    // A surface rig stands at every hole: its mast is at its front.
    const collar = vec(hole.collar_m, [0, 0, 0]);
    const foot: Vec3 = [collar[0], collar[1], ground.centre[2]];
    return {
      body: { origin: along(foot, ground.forward, -MAST_OFFSET_M), forward: ground.forward, left: ground.left, moved_m: 0 },
      boom: null,
    };
  }
  const mount = mountOf(rig, ground, reach, hole);
  const park = parkOf(site, rig);
  // The carrier stays on the centre line where it can; it moves to the side by the
  // least that brings the hole into reach.
  let shift = 0;
  let range = forwardRange(mount.left_m, mount.up_m, reach);
  const steps = Math.ceil(Math.abs(mount.left_m) / LATERAL_STEP_M);
  for (let k = 1; !range && k <= steps; k++) {
    shift = Math.sign(mount.left_m) * Math.min(k * LATERAL_STEP_M, Math.abs(mount.left_m));
    range = forwardRange(mount.left_m - shift, mount.up_m, reach);
  }
  const reachable = range !== null;
  // Too high or too low for any place: the carrier goes below the mount and the boom
  // is drawn as far as it goes. The feed is where the hole is all the same.
  const forward_m = range ? clamp(park, mount.forward_m - range[1], mount.forward_m - range[0]) : mount.forward_m;
  const origin = add(ground.centre, add(times(ground.forward, forward_m), times(ground.left, shift)));
  const pivot: Vec3 = [origin[0], origin[1], origin[2] + reach.pivotHeight_m];
  const to = sub(mount.at, pivot);
  const ahead = dot(to, ground.forward);
  const left = dot(to, ground.left);
  const flat = Math.hypot(ahead, left);
  return {
    body: { origin, forward: ground.forward, left: ground.left, moved_m: Math.hypot(forward_m - park, shift) },
    boom: {
      pivot,
      mount: mount.at,
      swing_deg: flat > 1e-9 ? deg(Math.atan2(left, ahead)) : 0,
      lift_deg: deg(Math.atan2(to[2], flat)),
      extension_m: norm(to) - reach.boom_m,
      reachable,
    },
  };
}

/** The pose of the rig. */
export function poseOf(input: PoseInput): Pose {
  const { site, rig, hole, state } = input;
  const ground = groundOf(site);
  const feed = feedOf(rig, ground, hole);
  const { body, boom } = place(site, rig, ground, hole);
  const collar = vec(hole.collar_m, [0, 0, 0]);
  const at = (s: number): Vec3 => along(collar, feed.direction, s);

  const pulled = state === "END";
  const rod = rig.rod_length_m ?? null;
  const stroke = rig.display.stroke_m;
  const rods = pulled
    ? 1
    : Math.max(1, Math.round(input.rods ?? rodsAt(input.md_m, rig.first_rod_length_m ?? rod, rod, state)));
  const length = stringLength(rods, rig);
  let bit_s = pulled || input.md_m === null ? -STANDOFF_M : Math.min(input.md_m, length);
  if (state === "ANTI_JAM") bit_s -= JAM_BACKOFF_M;
  const top_s = bit_s - length;

  // While a rod is changed the string stays in the hole; the head runs back by a
  // rod, the new rod comes in between, and the count goes up when the state ends.
  let head_s = top_s - CHUCK_M;
  let adding: Pose["adding"] = null;
  if (state === "ROD_CHANGE" && rod !== null) {
    const total = rig.rod_change_s ?? null;
    const age = input.stateAge_s ?? null;
    const phase = total && total > 0 && age !== null ? clamp(age / total, 0, 1) : 1;
    head_s -= rod * clamp(phase / RETRACT_SHARE, 0, 1);
    if (phase >= RETRACT_SHARE) {
      const progress = clamp((phase - RETRACT_SHARE) / ADD_SHARE, 0, 1);
      adding = { from: at(top_s - rod), to: at(top_s), progress };
    }
  }

  // Whatever is asked for, the head is drawn on the feed.
  head_s = Math.max(head_s, -GAP_M - feed.length_m + HEAD_ROOM_M);

  const first = rig.first_rod_length_m ?? rod;
  const joints_s: number[] = [];
  if (rod !== null && first !== null) {
    for (let k = 0; k < rods - 1; k++) joints_s.push(bit_s - first - k * rod);
  }
  const warning = (input.warningStates ?? DEFAULT_WARNING_STATES).includes(state);
  return {
    state,
    feed,
    feedTilt_deg: deg(Math.asin(clamp(feed.direction[2], -1, 1))),
    feedSwing_deg:
      Math.hypot(dot(feed.direction, ground.forward), dot(feed.direction, ground.left)) > 1e-9
        ? deg(Math.atan2(dot(feed.direction, ground.left), dot(feed.direction, ground.forward)))
        : 0,
    head: { at: at(head_s), s_m: head_s, travel_m: head_s + CHUCK_M + stroke },
    bit: at(bit_s),
    bit_s_m: bit_s,
    rods,
    string: { top: at(top_s), top_s_m: top_s, joints_s_m: joints_s, joints: joints_s.map(at) },
    adding,
    body,
    boom,
    rotating: ROTATING.has(state),
    hammering: rig.method !== "ROTARY" && HAMMERING.has(state),
    flushing: state === "FLUSH_ONLY",
    warning,
    pulled,
  };
}
