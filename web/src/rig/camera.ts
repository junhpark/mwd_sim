// Where the camera stands (docs/PHASE5.md, design 4). Pure: points of ENU in, a
// place and a target of ENU out. The camera is the screen's own business; nothing
// of it reaches a number on the screen.

import type { Schemas } from "../api/client";
import type { Pose, Vec3 } from "./pose";

export interface View {
  position: Vec3;
  target: Vec3;
}

const add = (a: Vec3, b: Vec3): Vec3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const times = (a: Vec3, k: number): Vec3 => [a[0] * k, a[1] * k, a[2] * k];

/** The points that a rig reaches: the corners of its carrier, the ends of the feed, the bit. */
export function rigPoints(pose: Pose, rig: Schemas["Rig"]): Vec3[] {
  const [length, width, height] = rig.display.body_m as [number, number, number];
  const { origin, forward, left } = pose.body;
  const points: Vec3[] = [pose.feed.front, pose.feed.back, pose.bit, pose.head.at];
  for (const back of [0, -length]) {
    for (const side of [-width / 2, width / 2]) {
      for (const up of [0, height]) {
        points.push(add(add(add(origin, times(forward, back)), times(left, side)), [0, 0, up]));
      }
    }
  }
  if (pose.boom) points.push(pose.boom.pivot, pose.boom.mount);
  return points;
}

const dot = (a: Vec3, b: Vec3): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: Vec3, b: Vec3): Vec3 => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
];

function unit(a: Vec3, fallback: Vec3): Vec3 {
  const length = Math.hypot(a[0], a[1], a[2]);
  return length > 1e-9 ? times(a, 1 / length) : fallback;
}

/** The axes of a camera that looks against `from` with the vertical up: right, up, back. */
export function cameraAxes(from: Vec3): [Vec3, Vec3, Vec3] {
  const back = unit(from, [0, -1, 0]);
  const right = unit(cross([0, 0, 1], back), [1, 0, 0]);
  return [right, cross(back, right), back];
}

/**
 * A view from the direction `from` (target to camera) in which all `points` fit:
 * the nearest place from which none is outside a frame with a vertical field of view
 * of `fovDeg` and the given width over height, and a margin around them.
 */
export function fitView(points: Vec3[], from: Vec3, fovDeg: number, aspect: number, margin = 1.1): View {
  const [right, up, back] = cameraAxes(from);
  const across = points.map((point) => dot(point, right));
  const above = points.map((point) => dot(point, up));
  const near = points.map((point) => dot(point, back));
  const middle = (values: number[]) => (Math.min(...values) + Math.max(...values)) / 2;
  const [cx, cy, cz] = [middle(across), middle(above), middle(near)];
  const vertical = Math.tan((fovDeg * Math.PI) / 180 / 2);
  const level = vertical * aspect;
  // A point that is nearer to the camera needs the camera further back.
  let distance = 1e-6;
  for (let k = 0; k < points.length; k++) {
    const wide = Math.max(Math.abs(across[k]! - cx) / level, Math.abs(above[k]! - cy) / vertical);
    distance = Math.max(distance, wide * margin + (near[k]! - cz));
  }
  const target = add(add(times(right, cx), times(up, cy)), times(back, cz));
  return { position: add(target, times(back, distance)), target };
}

export type CameraName = "section" | "seat" | "wide";
export const CAMERAS: readonly CameraName[] = ["section", "seat", "wide"];

export interface Shot extends View {
  fovDeg: number;
}

/** What a camera is placed by: the cut, the pose of the rig waiting at the hole, the hole's toe. */
export interface Stage {
  rig: Schemas["Rig"];
  pose: Pose; // of the rig at the hole, before it starts
  normal: Vec3; // of the cut, towards the viewer
  right: Vec3; // on the cut, level
  toe: Vec3; // the planned end of the hole
  around: Vec3[]; // the corners of what the site draws
}

export const SECTION_FOV_DEG = 30;
export const SEAT_FOV_DEG = 58;
const FOLLOW_M = 2.4; // half of what "follow the bit" keeps in view

// The operator's place on each carrier: back from the front, to the left, above the ground.
const SEAT: Record<string, Vec3> = {
  surface: [-1.25, -0.85, 2.45],
  jumbo: [-3.6, 0, 1.95],
  longhole: [-3.0, 0, 1.85],
};

const sum = (...parts: Vec3[]): Vec3 => parts.reduce(add, [0, 0, 0]);

/**
 * The three cameras. "section" looks square at the cut, a little from above and
 * from behind the carrier, at the rig and the whole hole; "seat" looks from the
 * operator's place at the mouth of the hole; "wide" shows the site. With `follow`
 * the section stays close around the bit and the seat looks at it.
 */
export function cameraShot(name: CameraName, stage: Stage, aspect: number, follow: Vec3 | null): Shot {
  const { pose, normal, right } = stage;
  const up: Vec3 = [0, 0, 1];
  if (name === "seat") {
    const seat = SEAT[stage.rig.kind] ?? SEAT.jumbo!;
    const side = seat[1] * (stage.rig.kind === "surface" ? stage.rig.display.body_m[1]! / 1.7 : 1);
    const position = sum(pose.body.origin, times(pose.body.forward, seat[0]), times(pose.body.left, side), [0, 0, seat[2]]);
    return { position, target: follow ?? pose.feed.front, fovDeg: SEAT_FOV_DEG };
  }
  if (name === "wide") {
    const from = sum(normal, times(right, -0.7), times(up, 0.55));
    return { ...fitView([...stage.around, ...rigPoints(pose, stage.rig)], from, SECTION_FOV_DEG, aspect), fovDeg: SECTION_FOV_DEG };
  }
  const from = sum(normal, times(right, -0.16), times(up, 0.14));
  const points = follow
    ? [-1, 1].flatMap((a) => [-1, 1].map((b) => sum(follow, times(right, a * FOLLOW_M), times(up, b * FOLLOW_M))))
    : [...rigPoints(pose, stage.rig), stage.toe];
  return { ...fitView(points, from, SECTION_FOV_DEG, aspect), fovDeg: SECTION_FOV_DEG };
}
