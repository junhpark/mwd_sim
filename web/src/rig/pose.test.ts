import { describe, expect, it } from "vitest";

import { cameraAxes, fitView, rigPoints } from "./camera";
import {
  CHUCK_M,
  forwardRange,
  GAP_M,
  groundOf,
  HEAD_ROOM_M,
  JAM_BACKOFF_M,
  MOUNT_DROP_M,
  MOUNT_FRACTION,
  parkOf,
  poseOf,
  type PoseInput,
  REACH,
  rodsAt,
  STANDOFF_M,
  stringLength,
  type Vec3,
} from "./pose";
import { type Sample, SAMPLES } from "./samples";

const sub = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a: Vec3, b: Vec3): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const norm = (a: Vec3): number => Math.hypot(...a);
const v = (a: number[]): Vec3 => [a[0]!, a[1]!, a[2]!];
/** A direction of the server (rounded to six digits) as a unit vector. */
const u = (a: number[]): Vec3 => {
  const length = Math.hypot(a[0]!, a[1]!, a[2]!);
  return [a[0]! / length, a[1]! / length, a[2]! / length];
};

function expectVec(got: Vec3, want: Vec3, digits = 9) {
  for (let k = 0; k < 3; k++) expect(got[k]).toBeCloseTo(want[k]!, digits);
}

function input(sample: Sample, index: number, md_m: number | null, state: string, more: Partial<PoseInput> = {}): PoseInput {
  return { site: sample.site, rig: sample.rig, hole: sample.site.holes[index]!, md_m, state, ...more };
}

// A vertical hole down (bench), a horizontal one (drift face) and one upwards (fan).
const CASES: [string, Sample, number][] = [
  ["bench", SAMPLES.bench, 0],
  ["drift", SAMPLES.drift, 4],
  ["fan", SAMPLES.fan, 1],
  ["fan, straight up", SAMPLES.fan, 2],
  ["dth", SAMPLES.dth, 2],
];

describe("the feed and the bit", () => {
  it.each(CASES)("%s: the feed lies along the hole and the bit is at the depth", (_name, sample, index) => {
    const hole = sample.site.holes[index]!;
    const d = u(hole.direction);
    for (const md of [0.2, 1.0, hole.length_m - 0.3]) {
      const pose = poseOf(input(sample, index, md, "DRILL"));
      expectVec(pose.feed.direction, d);
      // Front and back of the feed are on the axis of the hole, before the rock.
      const front = sub(pose.feed.front, v(hole.collar_m));
      expectVec(front, [-GAP_M * d[0], -GAP_M * d[1], -GAP_M * d[2]]);
      expect(norm(sub(pose.feed.back, pose.feed.front))).toBeCloseTo(sample.rig.display.feed_length_m, 9);
      expect(dot(sub(pose.feed.back, pose.feed.front), d)).toBeCloseTo(-sample.rig.display.feed_length_m, 9);
      expect(dot(pose.feed.side, d)).toBeCloseTo(0, 9); // the beam is beside the string
      expect(norm(pose.feed.side)).toBeCloseTo(1, 9);
      // The bit is the point of the hole at md_m.
      expectVec(pose.bit, [hole.collar_m[0]! + md * d[0], hole.collar_m[1]! + md * d[1], hole.collar_m[2]! + md * d[2]]);
      expect(pose.bit_s_m).toBeCloseTo(md, 12);
      // The head and the top of the string are on the axis, the head inside the feed.
      const head = dot(sub(pose.head.at, v(hole.collar_m)), d);
      expect(norm(sub(pose.head.at, v(hole.collar_m)))).toBeCloseTo(Math.abs(head), 9);
      expect(head).toBeLessThan(-GAP_M);
      expect(head).toBeGreaterThan(-GAP_M - sample.rig.display.feed_length_m);
      expect(pose.string.top_s_m).toBeCloseTo(md - stringLength(pose.rods, sample.rig), 9);
      expect(head).toBeCloseTo(pose.string.top_s_m - CHUCK_M, 9);
    }
  });

  it("the tilt of the feed is that of the hole", () => {
    expect(poseOf(input(SAMPLES.bench, 0, 1, "DRILL")).feedTilt_deg).toBeCloseTo(-90, 9);
    expect(poseOf(input(SAMPLES.drift, 0, 1, "DRILL")).feedTilt_deg).toBeCloseTo(0, 9);
    expect(poseOf(input(SAMPLES.fan, 2, 1, "DRILL")).feedTilt_deg).toBeCloseTo(90, 9);
    expect(poseOf(input(SAMPLES.fan, 0, 1, "DRILL")).feedTilt_deg).toBeCloseTo(35, 4);
    // A hole along the drift is straight ahead of the carrier.
    expect(poseOf(input(SAMPLES.drift, 0, 1, "DRILL")).feedSwing_deg).toBeCloseTo(0, 9);
  });

  it("the head goes forward as the hole gets deeper", () => {
    const travel = [0, 0.5, 1, 2, 3.9].map((md) => poseOf(input(SAMPLES.drift, 0, md, "DRILL")).head.travel_m);
    expect(travel).toEqual([...travel].sort((a, b) => a - b));
    expect(travel[4]! - travel[0]!).toBeCloseTo(3.9, 9);
    expect(travel[4]).toBeLessThanOrEqual(SAMPLES.drift.rig.display.stroke_m);
  });

  it("the head stays on the feed whatever is asked for", () => {
    // A rod change far from a connection depth does not happen; it is drawn all the same.
    for (const sample of [SAMPLES.bench, SAMPLES.drift, SAMPLES.fan]) {
      const pose = poseOf(input(sample, 0, 0.5, "ROD_CHANGE", { rods: 1 }));
      expect(pose.head.s_m).toBeGreaterThanOrEqual(-GAP_M - sample.rig.display.feed_length_m + HEAD_ROOM_M - 1e-12);
      expect(pose.head.s_m).toBeLessThan(-GAP_M);
    }
  });

  it("before the hole starts the bit waits a little before the rock", () => {
    const waiting = poseOf(input(SAMPLES.bench, 0, null, "POSITION"));
    expect(waiting.bit_s_m).toBe(-STANDOFF_M);
    expect(waiting.rotating || waiting.hammering || waiting.pulled).toBe(false);
    // While the bit runs up to the rock the depth sensor reads below zero.
    expect(poseOf(input(SAMPLES.bench, 0, -0.05, "APPROACH")).bit_s_m).toBe(-0.05);
  });
});

describe("the rods", () => {
  it("their number follows from the depth and the rod length; one more after a change", () => {
    // 10 m pipes.
    expect(rodsAt(0.4, 10, 10, "DRILL")).toBe(1);
    expect(rodsAt(9.99, 10, 10, "DRILL")).toBe(1);
    expect(rodsAt(10, 10, 10, "ROD_CHANGE")).toBe(1);
    expect(rodsAt(10, 10, 10, "DRILL")).toBe(2);
    expect(rodsAt(14.2, 10, 10, "LIMIT")).toBe(2);
    // 1.8 m rods, a first rod of 1.2 m.
    expect(rodsAt(1.1, 1.2, 1.8, "DRILL")).toBe(1);
    expect(rodsAt(1.2, 1.2, 1.8, "ROD_CHANGE")).toBe(1);
    expect(rodsAt(2.9, 1.2, 1.8, "DRILL")).toBe(2);
    expect(rodsAt(3.0, 1.2, 1.8, "ROD_CHANGE")).toBe(2);
    expect(rodsAt(3.0, 1.2, 1.8, "DRILL")).toBe(3);
    expect(rodsAt(6.59, 1.2, 1.8, "DRILL")).toBe(4);
    expect(rodsAt(6.6, 1.2, 1.8, "DRILL")).toBe(5);
    // No depth yet, or a rig that drills in one pass.
    expect(rodsAt(null, 1.8, 1.8, "POSITION")).toBe(1);
    expect(rodsAt(3, null, null, "DRILL")).toBe(1);
  });

  it("the pose takes the count of the logger where there is one", () => {
    const rig = SAMPLES.fan.rig;
    expect(poseOf(input(SAMPLES.fan, 2, 4.0, "DRILL")).rods).toBe(3);
    expect(poseOf(input(SAMPLES.fan, 2, 3.6, "DRILL", { rods: 2 })).rods).toBe(2);
    const pose = poseOf(input(SAMPLES.fan, 2, 4.0, "DRILL", { rods: 3 }));
    expect(pose.string.joints_s_m).toHaveLength(2);
    expect(pose.string.joints_s_m[0]).toBeCloseTo(4.0 - 1.8, 9);
    expect(pose.string.joints_s_m[1]).toBeCloseTo(4.0 - 3.6, 9);
    expect(pose.string.top_s_m).toBeCloseTo(4.0 - 3 * rig.rod_length_m!, 9);
  });

  it("a rod change: the head runs back, a rod comes in, and the head starts from the rear", () => {
    const sample = SAMPLES.fan;
    const rod = sample.rig.rod_length_m!;
    const total = sample.rig.rod_change_s!;
    const before = poseOf(input(sample, 2, 1.8, "DRILL", { rods: 1 }));
    const at = (share: number) => poseOf(input(sample, 2, 1.8, "ROD_CHANGE", { rods: 1, stateAge_s: share * total }));
    expect(before.head.travel_m).toBeCloseTo(sample.rig.display.stroke_m, 9);
    expect(at(0).head.travel_m).toBeCloseTo(before.head.travel_m, 9); // no jump into the state
    expect(at(0).adding).toBeNull();
    expect(at(0.2).head.travel_m).toBeCloseTo(before.head.travel_m - rod / 2, 9);
    expect(at(0.4).head.travel_m).toBeCloseTo(before.head.travel_m - rod, 9);
    expect(at(0.55).adding!.progress).toBeCloseTo(0.5, 9);
    expect(at(0.9).adding!.progress).toBe(1);
    // The string does not move while the rod is changed, and the count is the old one.
    for (const share of [0, 0.3, 0.6, 1]) {
      expect(at(share).bit_s_m).toBe(1.8);
      expect(at(share).rods).toBe(1);
      expect(at(share).rotating).toBe(false);
    }
    // The new rod fills the room between the head and the string.
    const during = at(1);
    expectVec(during.adding!.to, during.string.top);
    expect(norm(sub(during.adding!.to, during.adding!.from))).toBeCloseTo(rod, 9);
    // After the change: one rod more, and no jump of the head out of the state.
    const after = poseOf(input(sample, 2, 1.8, "DRILL", { rods: 2 }));
    expect(after.rods).toBe(2);
    expect(after.adding).toBeNull();
    expect(after.head.travel_m).toBeCloseTo(during.head.travel_m, 9);
    expectVec(after.head.at, during.head.at);
    // Without a time in the state the change is drawn as done.
    expect(poseOf(input(sample, 2, 1.8, "ROD_CHANGE", { rods: 1 })).head.travel_m).toBeCloseTo(during.head.travel_m, 9);
  });
});

describe("the states", () => {
  const pose = (state: string, more: Partial<PoseInput> = {}) => poseOf(input(SAMPLES.drift, 0, 2.0, state, more));

  it("turning, hammering, flushing and the lamp follow the state", () => {
    for (const state of ["COLLAR", "DRILL", "LIMIT"]) {
      expect(pose(state).rotating).toBe(true);
      expect(pose(state).hammering).toBe(true);
    }
    for (const state of ["POSITION", "APPROACH", "ROD_CHANGE", "FLUSH_ONLY", "STOP", "FAULT", "END"]) {
      expect(pose(state).rotating).toBe(false);
      expect(pose(state).hammering).toBe(false);
    }
    expect(pose("FLUSH_ONLY").flushing).toBe(true);
    expect(pose("DRILL").flushing).toBe(false);
    expect(["LIMIT", "ANTI_JAM", "FAULT"].map((state) => pose(state).warning)).toEqual([true, true, true]);
    expect(["DRILL", "STOP", "ROD_CHANGE", "END"].map((state) => pose(state).warning)).toEqual([false, false, false, false]);
    expect(pose("LIMIT", { warningStates: ["FAULT"] }).warning).toBe(false); // the list of the server holds
    // A rotary rig does not hammer.
    expect(poseOf(input(SAMPLES.bench, 0, 2, "DRILL")).hammering).toBe(false);
    expect(poseOf(input(SAMPLES.dth, 0, 2, "DRILL")).hammering).toBe(true);
  });

  it("a stop holds the bit where it is; a jam pulls the picture back a little", () => {
    expect(pose("STOP").bit_s_m).toBe(2.0);
    expect(pose("FAULT").bit_s_m).toBe(2.0);
    expect(pose("FLUSH_ONLY").bit_s_m).toBe(2.0);
    expect(pose("ANTI_JAM").bit_s_m).toBeCloseTo(2.0 - JAM_BACKOFF_M, 12);
    // A re-entry is drawn where the depth sensor says the bit is.
    expect(poseOf(input(SAMPLES.drift, 0, 0.4, "REENTRY")).bit_s_m).toBe(0.4);
    expect(poseOf(input(SAMPLES.drift, 0, 0.4, "REENTRY")).rotating).toBe(true);
  });

  it("at the end the rods are out of the hole", () => {
    const end = poseOf(input(SAMPLES.fan, 0, 6.0, "END", { rods: 4 }));
    expect(end.pulled).toBe(true);
    expect(end.rods).toBe(1);
    expect(end.bit_s_m).toBe(-STANDOFF_M);
    expect(end.string.joints).toEqual([]);
  });
});

describe("the carrier and the boom", () => {
  it.each([
    ["drift", SAMPLES.drift],
    ["fan", SAMPLES.fan],
  ] as const)("%s: the boom reaches every hole from one place, inside its limits", (_name, sample) => {
    const kind = sample.rig.kind as "jumbo" | "longhole";
    const reach = REACH[kind];
    const park = parkOf(sample.site, sample.rig);
    const ground = groundOf(sample.site);
    const origins: Vec3[] = [];
    for (let index = 0; index < sample.site.holes.length; index++) {
      const pose = poseOf(input(sample, index, 1, "DRILL"));
      const boom = pose.boom!;
      expect(boom.reachable).toBe(true);
      expect(Math.abs(boom.swing_deg)).toBeLessThanOrEqual(reach.swing_deg + 1e-6);
      expect(boom.lift_deg).toBeGreaterThanOrEqual(reach.lift_deg[0] - 1e-6);
      expect(boom.lift_deg).toBeLessThanOrEqual(reach.lift_deg[1] + 1e-6);
      expect(boom.extension_m).toBeGreaterThanOrEqual(-1e-9);
      expect(boom.extension_m).toBeLessThanOrEqual(reach.extension_m + 1e-9);
      expect(norm(sub(boom.mount, boom.pivot))).toBeCloseTo(sample.rig.display.boom_length_m + boom.extension_m, 9);
      // The boom holds the feed at its middle, on the side of the beam.
      const hole = sample.site.holes[index]!;
      const held = sub(boom.mount, v(hole.collar_m));
      expect(dot(held, u(hole.direction))).toBeCloseTo(-GAP_M - MOUNT_FRACTION * sample.rig.display.feed_length_m, 9);
      expect(dot(held, pose.feed.side)).toBeCloseTo(MOUNT_DROP_M, 9);
      expect(norm(held) ** 2).toBeCloseTo(dot(held, u(hole.direction)) ** 2 + MOUNT_DROP_M ** 2, 9);
      expect(pose.body.moved_m).toBeCloseTo(0, 9);
      origins.push(pose.body.origin);
    }
    // The carrier stands on the floor, on the centre line, behind the work.
    for (const origin of origins) {
      expectVec(origin, origins[0]!);
      expect(origin[2]).toBeCloseTo(sample.site.geometry.floor_z_m, 9);
      expect(dot(sub(origin, ground.centre), ground.left)).toBeCloseTo(0, 9);
      expect(dot(sub(origin, ground.centre), ground.forward)).toBeCloseTo(park, 9);
    }
    expect(park).toBeLessThan(0);
  });

  it("the carrier moves for a hole that the boom does not reach", () => {
    const sample = SAMPLES.drift;
    const first = sample.site.holes[0]!;
    const far = (collar: number[]) => ({ ...first, collar_m: collar });
    const reach = REACH.jumbo;
    const inLimits = (boom: NonNullable<ReturnType<typeof poseOf>["boom"]>) => {
      expect(Math.abs(boom.swing_deg)).toBeLessThanOrEqual(reach.swing_deg + 1e-6);
      expect(boom.lift_deg).toBeGreaterThanOrEqual(reach.lift_deg[0] - 1e-6);
      expect(boom.lift_deg).toBeLessThanOrEqual(reach.lift_deg[1] + 1e-6);
      expect(boom.extension_m).toBeGreaterThanOrEqual(-1e-9);
      expect(boom.extension_m).toBeLessThanOrEqual(reach.extension_m + 1e-9);
    };
    // Further along the drift: the carrier follows on the centre line.
    const ahead = poseOf({ ...input(sample, 0, 1, "DRILL"), hole: far([first.collar_m[0]! + 6, first.collar_m[1]!, first.collar_m[2]!]) });
    expect(ahead.boom!.reachable).toBe(true);
    expect(ahead.body.moved_m).toBeGreaterThan(3);
    inLimits(ahead.boom!);
    // Far to the side: the carrier moves sideways as well, by no more than needed.
    const beside = poseOf({ ...input(sample, 0, 1, "DRILL"), hole: far([first.collar_m[0]!, first.collar_m[1]! - 7, first.collar_m[2]!]) });
    expect(beside.boom!.reachable).toBe(true);
    expect(beside.body.moved_m).toBeGreaterThan(1);
    expect(beside.body.moved_m).toBeLessThan(7);
    inLimits(beside.boom!);
    // Out of reach in height: said so, and the feed is at the hole all the same.
    const high = poseOf({ ...input(sample, 0, 1, "DRILL"), hole: far([first.collar_m[0]!, first.collar_m[1]!, first.collar_m[2]! + 9]) });
    expect(high.boom!.reachable).toBe(false);
    expectVec(high.bit, [first.collar_m[0]! + 1, first.collar_m[1]!, first.collar_m[2]! + 9]);
  });

  it("a surface rig stands at every hole, on the bench, along the face", () => {
    const sample = SAMPLES.bench;
    const poses = sample.site.holes.map((_hole, index) => poseOf(input(sample, index, 1, "DRILL")));
    for (const [index, pose] of poses.entries()) {
      const hole = sample.site.holes[index]!;
      expect(pose.boom).toBeNull();
      expect(pose.body.origin[2]).toBe(sample.site.geometry.top_z_m);
      // The mast is at the front of the carrier, which heads along the free face.
      expect(dot(pose.body.forward, v(sample.site.geometry.face!.normal))).toBeCloseTo(0, 9);
      const toHole = sub(v(hole.collar_m), pose.body.origin);
      expect(dot(toHole, pose.body.forward)).toBeGreaterThan(0);
      expect(dot(toHole, pose.body.left)).toBeCloseTo(0, 9);
      // The beam of the mast is on the side of the carrier.
      expect(dot(pose.feed.side, pose.body.forward)).toBeCloseTo(-1, 9);
    }
    expect(poses[1]!.body.origin[0] - poses[0]!.body.origin[0]).toBeCloseTo(6, 9); // the spacing of the holes
  });

  it("the range of a boom is empty where a point is out of reach", () => {
    const reach = { ...REACH.jumbo, boom_m: 4 };
    expect(forwardRange(0, 0, reach)).toEqual([4, 5.5]);
    expect(forwardRange(0, 6, reach)).toBeNull(); // higher than the boom is long
    const [low, high] = forwardRange(2, 0, reach)!;
    expect(low).toBeCloseTo(Math.sqrt(12), 9); // the boom at its shortest
    expect(high).toBeCloseTo(Math.sqrt(5.5 ** 2 - 4), 9);
    const [steep] = forwardRange(0, 3, reach)!;
    expect(steep).toBeCloseTo(3 / Math.tan((45 * Math.PI) / 180), 9); // the lift limit
    expect(forwardRange(0, 3.9, reach)).toBeNull(); // too steep for a boom this long
  });
});

describe("the camera", () => {
  it("stands where everything fits, and no further away", () => {
    const points: Vec3[] = [
      [0, 0, 0],
      [4, 0, 0],
      [0, 2, 0],
      [0, 0, 6],
    ];
    const margin = 1.1;
    for (const [from, fov, aspect] of [
      [[0, -2, 0], 40, 1.5],
      [[0, -1, 0], 40, 0.5],
      [[1, -1, 0.4], 30, 2.2],
    ] as [Vec3, number, number][]) {
      const view = fitView(points, from, fov, aspect, margin);
      const [right, up, back] = cameraAxes(from);
      // The camera is on the line through the target, in the direction asked for.
      const out = sub(view.position, view.target);
      expect(dot(out, right)).toBeCloseTo(0, 9);
      expect(dot(out, up)).toBeCloseTo(0, 9);
      expect(dot(out, back)).toBeGreaterThan(0);
      // How far each point is from the middle of the frame, as a share of the half frame.
      const vertical = Math.tan((fov * Math.PI) / 360);
      const shares = points.map((point) => {
        const seen = sub(point, view.position);
        const depth = -dot(seen, back);
        expect(depth).toBeGreaterThan(0);
        return Math.max(Math.abs(dot(seen, right)) / (depth * vertical * aspect), Math.abs(dot(seen, up)) / (depth * vertical));
      });
      expect(Math.max(...shares)).toBeLessThanOrEqual(1 / margin + 1e-9);
      expect(Math.max(...shares)).toBeGreaterThan(1 / margin - 1e-6); // tight
    }
    // Seen along the north, the middle of the picture is the middle of the points.
    expect(fitView(points, [0, -2, 0], 40, 1.5).target).toEqual([2, 1, 3]);
  });

  it("the points of a rig hold its carrier, its feed and its bit", () => {
    const pose = poseOf(input(SAMPLES.drift, 0, 1, "DRILL"));
    const points = rigPoints(pose, SAMPLES.drift.rig);
    expect(points).toContainEqual(pose.bit);
    expect(points).toContainEqual(pose.feed.back);
    expect(points).toContainEqual(pose.boom!.pivot);
    const [length, , height] = SAMPLES.drift.rig.display.body_m as [number, number, number];
    const along = points.map((point) => dot(sub(point, pose.body.origin), pose.body.forward));
    expect(Math.min(...along)).toBeCloseTo(-length, 9);
    expect(Math.max(...points.map((point) => point[2])) - pose.body.origin[2]).toBeGreaterThanOrEqual(height);
  });
});
