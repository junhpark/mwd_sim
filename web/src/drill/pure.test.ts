import { describe, expect, it } from "vitest";

import { cameraShot, type Stage } from "../rig/camera";
import { poseOf, type Vec3 } from "../rig/pose";
import { type Sample, SAMPLES } from "../rig/samples";
import { isDark } from "../tracks/draw";
import { arrive, type Motion, shownAt, START } from "./motion";
import { dropNote, settingProblem } from "./Controls";
import { angleOf, arcPath, bandOf, decimalsOf, pointAt, share, shownValue, SWEEP_DEG } from "./gauge";
import { advance, closedAt, deepest, eventsAt, indexAt, momentAt, recordedOf, rowsUpTo, spanOf, takeRows } from "./replay";
import { cellAt, depthOf, paintPanel, panelSize, reveal, runsUpTo } from "./rock";
import { actionOf, cycle, isEntry, newestAfter } from "./shortcuts";
import { cutOf, holeStrip, onCut, sitePanels } from "./shape";
import { CONSOLE_COLORS } from "./theme";
import { warningsOf } from "./warning";

const sub = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a: Vec3, b: Vec3): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const v = (a: number[]): Vec3 => [a[0]!, a[1]!, a[2]!];

describe("the cut through a hole", () => {
  it.each([
    ["bench", SAMPLES.bench, [0, -1, 0], [1, 0, 0]],
    ["drift", SAMPLES.drift, [0, -1, 0], [1, 0, 0]],
    ["fan", SAMPLES.fan, [0, -1, 0], [1, 0, 0]],
  ] as const)("%s: the plane holds the axis of every hole that it is made for", (_name, sample, normal, right) => {
    for (const hole of sample.site.holes) {
      const cut = cutOf(sample.site, hole);
      expect(cut.point).toEqual(v(hole.collar_m));
      expect(dot(cut.normal, v(hole.direction))).toBeCloseTo(0, 6);
      for (let k = 0; k < 3; k++) {
        expect(cut.normal[k]).toBeCloseTo(normal[k]!, 6);
        expect(cut.right[k]).toBeCloseTo(right[k]!, 6);
      }
      expect(dot(cut.up, cut.normal)).toBeCloseTo(0, 9);
      expect(cut.up[2]).toBeCloseTo(1, 6);
      expect(onCut(cut, hole)).toBe(true);
    }
  });

  it("holes of one row and of one fan are on the same cut; those of another column are not", () => {
    const bench = SAMPLES.bench.site;
    expect(bench.holes.map((hole) => onCut(cutOf(bench, bench.holes[0]!), hole))).toEqual([true, true]);
    const fan = SAMPLES.fan.site;
    expect(fan.holes.every((hole) => onCut(cutOf(fan, fan.holes[2]!), hole))).toBe(true);
    // The face has three columns of two holes: a cut holds one column.
    const drift = SAMPLES.drift.site;
    const on = drift.holes.map((hole) => onCut(cutOf(drift, drift.holes[0]!), hole));
    expect(on.filter(Boolean)).toHaveLength(2);
    expect(on[0]).toBe(true);
  });

  it("a hole is a strip on the cut from its collar to the depth", () => {
    const hole = SAMPLES.fan.site.holes[1]!;
    const cut = cutOf(SAMPLES.fan.site, hole);
    const strip = holeStrip(cut, hole, 3, 0.2, 0);
    expect(strip).toHaveLength(4);
    for (const corner of strip) expect(dot(sub(corner, cut.point), cut.normal)).toBeCloseTo(0, 9);
    const along = strip.map((corner) => dot(sub(corner, cut.point), v(hole.direction)));
    expect(along[0]).toBeCloseTo(0, 6);
    expect(along[2]).toBeCloseTo(3, 5);
    expect(Math.hypot(...sub(strip[1]!, strip[0]!))).toBeCloseTo(0.2, 9);
    // Lifted off the cut towards the viewer.
    expect(dot(sub(holeStrip(cut, hole, 3, 0.2, 0.02)[0]!, strip[0]!), cut.normal)).toBeCloseTo(0.02, 9);
  });
});

describe("the pieces of a site", () => {
  const panels = (sample: Sample, index: number) => {
    const hole = sample.site.holes[index]!;
    const cut = cutOf(sample.site, hole);
    return { cut, hole, panels: sitePanels(sample.site, sample.rig, cut) };
  };
  const within = (corners: Vec3[], axis: number): [number, number] => [
    Math.min(...corners.map((corner) => corner[axis]!)),
    Math.max(...corners.map((corner) => corner[axis]!)),
  ];

  it("a bench: the cut face under the top, the top behind it, a sheet before it", () => {
    const { cut, panels: made } = panels(SAMPLES.bench, 0);
    expect(made.map((panel) => panel.surface)).toEqual(["cut", "ground", "glass"]);
    const [face, ground, glass] = made as [(typeof made)[number], (typeof made)[number], (typeof made)[number]];
    for (const corner of face.corners) expect(dot(sub(corner, cut.point), cut.normal)).toBeCloseTo(0, 9);
    expect(within(face.corners, 2)).toEqual([0, 16]); // from the bottom of the block to the bench top
    expect(within(face.corners, 0)[0]).toBeLessThan(0); // room for the carrier beside the first hole
    for (const corner of [...ground.corners, ...glass.corners]) expect(corner[2]).toBe(16);
    // Behind the cut is north of it, before it is south, as far as the free face.
    expect(within(ground.corners, 1)[0]).toBeCloseTo(6, 9);
    expect(within(glass.corners, 1)).toEqual([1, 6]);
  });

  it("a drift: rock ahead of the face, above the roof and below the floor; the opening is open", () => {
    const { cut, hole, panels: made } = panels(SAMPLES.drift, 0);
    const geometry = SAMPLES.drift.site.geometry;
    const faces = made.filter((panel) => panel.surface === "cut");
    expect(faces).toHaveLength(3);
    for (const face of faces) {
      for (const corner of face.corners) expect(dot(sub(corner, cut.point), cut.normal)).toBeCloseTo(0, 9);
    }
    // No piece of the cut covers the opening behind the face.
    const inside: Vec3 = [hole.collar_m[0]! - 2, hole.collar_m[1]!, (geometry.floor_z_m + geometry.roof_z_m!) / 2];
    const covers = (corners: Vec3[]) =>
      inside[0] > within(corners, 0)[0] && inside[0] < within(corners, 0)[1] && inside[2] > within(corners, 2)[0] && inside[2] < within(corners, 2)[1];
    expect(faces.some((face) => covers(face.corners))).toBe(false);
    // The rock ahead of the face holds the whole hole.
    const ahead = faces[0]!;
    expect(within(ahead.corners, 0)[0]).toBeCloseTo(hole.collar_m[0]!, 9);
    expect(within(ahead.corners, 0)[1]).toBeGreaterThanOrEqual(hole.collar_m[0]! + hole.length_m);
    // The floor is whole: the carrier stands on it.
    const floor = made.find((panel) => panel.surface === "floor")!;
    expect(within(floor.corners, 1)[1] - within(floor.corners, 1)[0]).toBeCloseTo(geometry.width_m!, 9);
    for (const corner of floor.corners) expect(corner[2]).toBe(geometry.floor_z_m);
    expect(made.filter((panel) => panel.surface === "face")).toHaveLength(1);
  });

  it("a fan: the rock around the drift on the plane of the fan holds every hole", () => {
    const { cut, panels: made } = panels(SAMPLES.fan, 2);
    const faces = made.filter((panel) => panel.surface === "cut");
    expect(faces).toHaveLength(4);
    for (const hole of SAMPLES.fan.site.holes) {
      const toe: Vec3 = [
        hole.collar_m[0]! + hole.direction[0]! * hole.length_m,
        hole.collar_m[1]! + hole.direction[1]! * hole.length_m,
        hole.collar_m[2]! + hole.direction[2]! * hole.length_m,
      ];
      expect(dot(sub(toe, cut.point), cut.normal)).toBeCloseTo(0, 5);
      const held = faces.some(
        (face) =>
          toe[0] >= within(face.corners, 0)[0] && toe[0] <= within(face.corners, 0)[1] && toe[2] >= within(face.corners, 2)[0] && toe[2] <= within(face.corners, 2)[1],
      );
      expect(held).toBe(true);
    }
    expect(made.filter((panel) => panel.surface === "floor")).toHaveLength(1);
  });
});

describe("the cameras", () => {
  function stage(sample: Sample, index: number): Stage {
    const hole = sample.site.holes[index]!;
    const cut = cutOf(sample.site, hole);
    const pose = poseOf({ site: sample.site, rig: sample.rig, hole, md_m: null, state: "POSITION" });
    const toe: Vec3 = [0, 1, 2].map((k) => hole.collar_m[k]! + hole.direction[k]! * hole.length_m) as Vec3;
    return { rig: sample.rig, pose, normal: cut.normal, right: cut.right, toe, around: sitePanels(sample.site, sample.rig, cut).flatMap((panel) => panel.corners) };
  }

  it.each([
    ["bench", SAMPLES.bench],
    ["drift", SAMPLES.drift],
    ["fan", SAMPLES.fan],
  ] as const)("%s: the section is seen from before the cut, the seat from the carrier", (_name, sample) => {
    const made = stage(sample, 0);
    const section = cameraShot("section", made, 1.8, null);
    expect(dot(sub(section.position, section.target), made.normal)).toBeGreaterThan(5);
    expect(section.position[2]).toBeGreaterThan(section.target[2]); // a little from above
    // The whole hole and the rig are in the view: the target is between them.
    const wide = cameraShot("wide", made, 1.8, null);
    expect(Math.hypot(...sub(wide.position, wide.target))).toBeGreaterThan(Math.hypot(...sub(section.position, section.target)) * 0.9);
    const seat = cameraShot("seat", made, 1.8, null);
    expect(seat.target).toEqual(made.pose.feed.front);
    expect(seat.fovDeg).toBeGreaterThan(section.fovDeg);
    const back = dot(sub(seat.position, made.pose.body.origin), made.pose.body.forward);
    expect(back).toBeLessThan(0);
    expect(back).toBeGreaterThan(-sample.rig.display.body_m[0]!);
    expect(seat.position[2] - made.pose.body.origin[2]).toBeGreaterThan(1.5);
  });

  it("following the bit keeps the section close around it", () => {
    const made = stage(SAMPLES.bench, 0);
    const bit: Vec3 = [7, 6, 4];
    const whole = cameraShot("section", made, 1.8, null);
    const close = cameraShot("section", made, 1.8, bit);
    close.target.forEach((value, k) => expect(value).toBeCloseTo(bit[k]!, 9));
    expect(Math.hypot(...sub(close.position, close.target))).toBeLessThan(Math.hypot(...sub(whole.position, whole.target)) / 2);
    cameraShot("seat", made, 1.8, bit).target.forEach((value, k) => expect(value).toBeCloseTo(bit[k]!, 9));
  });
});

describe("between two messages", () => {
  const reading = (t_s: number, md_m: number | null, state = "DRILL", rods = 1, hole = "H001") => ({ hole, t_s, md_m, state, rods });

  it("the depth is joined by a straight line, one message behind", () => {
    let motion: Motion = arrive(START, reading(10, 1.0), 1000);
    expect(shownAt(motion, 1000)).toMatchObject({ md_m: 1.0, t_s: 10, moving: false, stateAge_s: null });
    motion = arrive(motion, reading(12, 1.2), 1100);
    expect(shownAt(motion, 1100)).toMatchObject({ md_m: 1.0, t_s: 10, moving: true });
    expect(shownAt(motion, 1150)!.md_m).toBeCloseTo(1.1, 9);
    expect(shownAt(motion, 1150)!.t_s).toBeCloseTo(11, 9);
    expect(shownAt(motion, 1200)).toMatchObject({ md_m: 1.2, t_s: 12, moving: false });
    expect(shownAt(motion, 5000)!.md_m).toBe(1.2); // it does not run ahead
    expect(shownAt(START, 0)).toBeNull();
  });

  it("a pause, a late message and a new hole", () => {
    let motion = arrive(arrive(START, reading(10, 1.0), 1000), reading(12, 1.2), 1100);
    // The same reading again (the session is paused): nothing starts over.
    expect(arrive(motion, reading(12, 1.2), 1200)).toBe(motion);
    // A message that is late is joined over no more than 0.4 s.
    motion = arrive(motion, reading(14, 1.4), 3000);
    expect(shownAt(motion, 3200)!.md_m).toBeCloseTo(1.3, 9);
    expect(shownAt(motion, 3400)!.md_m).toBe(1.4);
    // Another hole is not joined to the last one.
    motion = arrive(motion, reading(0, null, "POSITION", 1, "H002"), 3500);
    expect(shownAt(motion, 3500)).toMatchObject({ md_m: null, t_s: 0, state: "POSITION", moving: false });
    // The bit appears where the sensor first reads it.
    motion = arrive(motion, reading(0.1, -0.09, "APPROACH", 1, "H002"), 3600);
    expect(shownAt(motion, 3601)!.md_m).toBe(-0.09);
  });

  it("the time in a state runs from the message that brought it", () => {
    let motion = arrive(arrive(START, reading(100, 1.79), 0), reading(102, 1.8), 100);
    expect(shownAt(motion, 200)!.stateAge_s).toBeNull(); // the screen did not see this state begin
    motion = arrive(motion, reading(104, 1.8, "ROD_CHANGE"), 200);
    expect(shownAt(motion, 200)).toMatchObject({ state: "ROD_CHANGE", stateAge_s: 0 });
    expect(shownAt(motion, 300)!.stateAge_s).toBeCloseTo(2, 9);
    motion = arrive(motion, reading(110, 1.8, "ROD_CHANGE"), 300);
    expect(shownAt(motion, 400)!.stateAge_s).toBeCloseTo(8, 9);
    motion = arrive(motion, reading(170, 1.8, "DRILL", 2), 400);
    expect(shownAt(motion, 500)).toMatchObject({ state: "DRILL", rods: 2 });
    expect(shownAt(motion, 500)!.stateAge_s).toBeCloseTo(60, 9);
  });
});

describe("the tracks on the console", () => {
  it("a dark surface is told from a light one", () => {
    expect(isDark(CONSOLE_COLORS.surface!)).toBe(true);
    expect(isDark("#ffffff")).toBe(false);
    expect(isDark("#12151a")).toBe(true);
    expect(isDark("#c2c2c2")).toBe(false);
  });
});

describe("a needle gauge", () => {
  it("the needle sweeps the scale and stops at its ends", () => {
    expect(angleOf(0, 0, 200)).toBe(-SWEEP_DEG);
    expect(angleOf(100, 0, 200)).toBe(0);
    expect(angleOf(200, 0, 200)).toBe(SWEEP_DEG);
    expect(angleOf(-5, 0, 200)).toBe(-SWEEP_DEG);
    expect(angleOf(999, 0, 200)).toBe(SWEEP_DEG);
    expect(share(5, 3, 3)).toBe(0); // a scale without a length
  });

  it("straight up is above the hub; the arc runs clockwise", () => {
    const [x, y] = pointAt(60, 54, 44, 0);
    expect(x).toBeCloseTo(60, 9);
    expect(y).toBeCloseTo(10, 9);
    expect(pointAt(60, 54, 44, 90)[0]).toBeCloseTo(104, 9);
    expect(arcPath(60, 54, 44, -120, 120)).toBe("M 21.89 76.00 A 44.00 44.00 0 1 1 98.11 76.00");
    expect(arcPath(60, 54, 44, -120, 0)).toBe("M 21.89 76.00 A 44.00 44.00 0 0 1 60.00 10.00");
  });

  it("values are shown with the server's coefficients; a missing value stays missing", () => {
    const bar = { factor: 1e-5, offset: 0 };
    expect(shownValue(bar, 12_000_000)).toBeCloseTo(120, 9);
    expect(shownValue(bar, null)).toBeNull();
    expect(shownValue(bar, undefined)).toBeNull();
    expect(shownValue(bar, Number.NaN)).toBeNull();
    expect(decimalsOf(200)).toBe(0);
    expect(decimalsOf(60)).toBe(1);
    expect(decimalsOf(2)).toBe(2);
  });

  it("a value is in the band of the scale that holds it", () => {
    const bands = [
      { kind: "low", low: 0, high: 20 },
      { kind: "normal", low: 20, high: 140 },
      { kind: "limit", low: 140, high: 200 },
    ];
    expect(bandOf({ bands }, 10)).toBe("low");
    expect(bandOf({ bands }, 86)).toBe("normal");
    expect(bandOf({ bands }, 150)).toBe("limit");
    expect(bandOf({ bands: [] }, 150)).toBe("normal");
  });
});

describe("a setting", () => {
  const feed = { name: "feed_pressure_bar", unit: "bar", low: 20, high: 140 };
  it("a value outside the limits is not sent, and the limits are named", () => {
    expect(settingProblem(feed, 86)).toBeNull();
    expect(settingProblem(feed, 20)).toBeNull();
    expect(settingProblem(feed, 141)).toContain("20~140 bar");
    expect(settingProblem(feed, 5)).toContain("20~140 bar");
    expect(settingProblem(feed, 0)).not.toBeNull();
    expect(settingProblem({ ...feed, high: null }, 5)).toContain("20 bar 이상");
    expect(settingProblem({ ...feed, high: null }, 5000)).toBeNull();
  });

  it("the note of a command that was not taken is put in the words of the screen", () => {
    expect(dropNote("not taken in state DRILL")).toBe("지금 상태: 천공 중");
    expect(dropNote("the hole has ended")).toBe("공이 끝났습니다");
    expect(dropNote("something else")).toBe("something else");
  });
});

describe("the warning lamp", () => {
  const rules = { warning_states: ["LIMIT", "ANTI_JAM", "FAULT"], warning_events: ["logger_gap", "depth_jump"] };
  it("is lit by the states and the open events that the server names", () => {
    expect(warningsOf(rules, "DRILL", [])).toEqual([]);
    expect(warningsOf(rules, "LIMIT", [])).toEqual(["LIMIT"]);
    expect(warningsOf(rules, "DRILL", [{ type: "flush_only" }])).toEqual([]);
    expect(warningsOf(rules, "ANTI_JAM", [{ type: "logger_gap" }, { type: "logger_gap" }, { type: "depth_jump" }])).toEqual([
      "ANTI_JAM",
      "logger_gap",
      "depth_jump",
    ]);
  });
});

describe("rock view", () => {
  // Two cells east, one north, four up; the lower half is unit 1, one cell is open.
  const grid = { origin: [0, 0, -4] as Vec3, cell: [1, 1, 1] as Vec3, shape: [2, 1, 4] as [number, number, number] };
  const units = Uint8Array.from([1, 1, 0, 0, 1, 1, 0, 0]);
  const voids = Uint8Array.from([0, 0, 0, 0, 0, 0, 1, 0]);
  const rock = { grid, units, voids };
  const colorOf = (unit: number): [number, number, number] => (unit === 1 ? [200, 0, 0] : [0, 0, 200]);
  const open: [number, number, number] = [9, 9, 9];
  const base: [number, number, number] = [60, 60, 60];
  // A panel in the plane north = 0.5 that is wider than the grid by one metre.
  const corners: Vec3[] = [
    [0, 0.5, -4],
    [3, 0.5, -4],
    [3, 0.5, 0],
    [0, 0.5, 0],
  ];
  const pixel = (bytes: Uint8Array, width: number, i: number, j: number) => [...bytes.subarray((j * width + i) * 4, (j * width + i) * 4 + 3)];

  it("a point is in the cell that holds it, or in none", () => {
    expect(cellAt(grid, [0.5, 0.5, -3.5])).toBe(0);
    expect(cellAt(grid, [1.5, 0.5, -0.5])).toBe(7);
    expect(cellAt(grid, [2.5, 0.5, -0.5])).toBe(-1);
    expect(cellAt(grid, [0.5, 0.5, 0.5])).toBe(-1);
  });

  it("a panel has the size of its pixels, within a most", () => {
    expect(panelSize(corners, 1)).toEqual([3, 4]);
    expect(panelSize(corners, 0.05, 40)).toEqual([30, 40]);
  });

  it("all of the rock: every pixel in the colour of its cell, open space in its own, none outside the grid", () => {
    const painted = paintPanel(corners, [3, 4], rock, colorOf, open);
    const all = reveal(painted, base, null);
    expect(pixel(all, 3, 0, 0)).toEqual([200, 0, 0]); // the lowest row is unit 1
    expect(pixel(all, 3, 0, 3)).toEqual([0, 0, 200]);
    expect(pixel(all, 3, 1, 2)).toEqual(open);
    expect(pixel(all, 3, 2, 0)).toEqual(base); // east of the grid
    expect([...painted.points.subarray(0, 3)]).toEqual([0.5, 0.5, -3.5]);
  });

  it("drilled: the rock shows down to the depth of the hole, and is grey below", () => {
    const painted = paintPanel(corners, [3, 4], rock, colorOf, open);
    const hole = { collar: [0.5, 0.5, 0] as Vec3, direction: [0, 0, -1] as Vec3, radial: false };
    const depth = depthOf(painted.points, hole);
    expect([...depth.subarray(0, 3)]).toEqual([3.5, 3.5, 3.5]);
    const none = reveal(painted, base, [{ depth, reached_m: 0 }]);
    for (let j = 0; j < 4; j++) expect(pixel(none, 3, 0, j)).toEqual(base);
    const some = reveal(painted, base, [{ depth, reached_m: 2 }]);
    expect(pixel(some, 3, 0, 3)).toEqual([0, 0, 200]); // 0.5 m deep
    expect(pixel(some, 3, 1, 2)).toEqual(open); // 1.5 m deep
    expect(pixel(some, 3, 0, 1)).toEqual(base); // 2.5 m deep: below the bit
    expect(pixel(some, 3, 0, 0)).toEqual(base);
    // A second hole that went deeper shows more.
    const more = reveal(painted, base, [
      { depth, reached_m: 2 },
      { depth, reached_m: 4 },
    ]);
    expect(pixel(more, 3, 0, 0)).toEqual([200, 0, 0]);
  });

  it("a fan shows the rock as far out as the hole went; nothing behind a collar", () => {
    const painted = paintPanel(corners, [3, 4], rock, colorOf, open);
    const up = { collar: [0.5, 0.5, -4] as Vec3, direction: [0, 0, 1] as Vec3, radial: true };
    const depth = depthOf(painted.points, up);
    expect(depth[0]).toBeCloseTo(0.5, 6); // straight above the collar
    expect(depth[1]).toBeCloseTo(Math.hypot(1, 0.5), 6); // one cell to the side
    const down = depthOf(painted.points, { ...up, collar: [0.5, 0.5, -2], direction: [0, 0, -1] });
    expect(Number.isNaN(down[9]!)).toBe(true); // above a collar of a hole that goes down
    expect(pixel(reveal(painted, base, [{ depth: down, reached_m: 99 }]), 3, 0, 3)).toEqual(base);
  });

  it("the rock band of the log stops at the depth that is shown", () => {
    const runs = [
      { from: 0, to: 2, unit: 0 },
      { from: 2, to: 5, unit: 1 },
      { from: 5, to: 6, unit: 0 },
    ];
    expect(runsUpTo(runs, null)).toBe(runs);
    expect(runsUpTo(runs, 3)).toEqual([
      { from: 0, to: 2, unit: 0 },
      { from: 2, to: 3, unit: 1 },
    ]);
    expect(runsUpTo(runs, 0)).toEqual([]);
  });
});

describe("replay", () => {
  const record = recordedOf({
    t_s: [0.1, 0.2, 0.3, null, 0.5],
    md_m: [-0.1, 0, 0.1, 9, 0.2],
    bottom_m: [0, 0, 0.1, 9, 0.2],
    state: ["APPROACH", "COLLAR", "DRILL", "DRILL", "ROD_CHANGE"],
    rod_count: [1, 1, 1, 1, 2],
    p_feed_A: [0, 1e6, 2e6, 9e6, null],
    mode: ["a", "a", "a", "a", "a"],
    quality: [0, 0, 0, 0, 0],
  });

  it("a sample table becomes a record; rows without a time are left out", () => {
    expect(record.t_s).toEqual([0.1, 0.2, 0.3, 0.5]);
    expect(record.state).toEqual(["APPROACH", "COLLAR", "DRILL", "ROD_CHANGE"]);
    expect(record.rods).toEqual([1, 1, 1, 2]);
    expect(Object.keys(record.values)).toEqual(["p_feed_A"]);
    expect(spanOf(record)).toEqual([0.1, 0.5]);
    expect(deepest(record)).toBe(0.2);
  });

  it("a moment is the last sample at or before the time", () => {
    expect(indexAt(record.t_s, 0)).toBe(0);
    expect(indexAt(record.t_s, 0.2)).toBe(1);
    expect(indexAt(record.t_s, 0.29)).toBe(1);
    expect(indexAt(record.t_s, 0.45)).toBe(2);
    expect(indexAt(record.t_s, 99)).toBe(3);
    expect(indexAt([], 1)).toBe(-1);
    expect(momentAt(record, 0.31)).toEqual({
      index: 2,
      t_s: 0.3,
      md_m: 0.1,
      bottom_m: 0.1,
      state: "DRILL",
      rods: 1,
      mode: "a",
      latest: { p_feed_A: 2e6 },
    });
    expect(momentAt(record, 0.5)?.latest.p_feed_A).toBeNull(); // a missing value stays missing
    expect(momentAt(recordedOf({}), 1)).toBeNull();
  });

  it("playing moves the time by the speed and stops at the ends", () => {
    expect(advance(10, 100, 20, [0, 60])).toBeCloseTo(12, 9);
    expect(advance(59.5, 100, 20, [0, 60])).toBe(60);
    expect(advance(-3, 0, 1, [0.1, 60])).toBe(0.1);
  });

  it("the log shows the rows that were closed at the depth", () => {
    const columns = { from_md_m: [0, 0.1, 0.2], to_md_m: [0.1, 0.2, 0.3], rop_m_s: [0.01, 0.02, null] };
    expect(rowsUpTo(columns, 0.2)).toEqual([
      { from_md_m: 0, to_md_m: 0.1, rop_m_s: 0.01 },
      { from_md_m: 0.1, to_md_m: 0.2, rop_m_s: 0.02 },
    ]);
    expect(rowsUpTo(columns, 0.05)).toEqual([]);
    expect(rowsUpTo(columns, null)).toEqual([]);
    expect(rowsUpTo(columns, 5)).toHaveLength(3);
    expect(closedAt(columns, 0.2)).toEqual([0, 1]);
    expect(takeRows({ a: [1, 2, 3], b: ["x", "y", "z"], c: undefined }, [0, 2])).toEqual({ a: [1, 3], b: ["x", "z"], c: undefined });
  });

  it("events are listed once they have begun and are open until they end", () => {
    const events = { t_start_s: [3, 10, 20, null], t_end_s: [5, 30, null, 1], type: ["collar", "limit", "depth_jump", "x"] };
    expect(eventsAt(events, 2)).toEqual({ begun: [], open: [] });
    expect(eventsAt(events, 12)).toEqual({ begun: [0, 1], open: [1] });
    expect(eventsAt(events, 30)).toEqual({ begun: [0, 1, 2], open: [] });
  });
});

describe("shortcuts", () => {
  const body = { tag: "BODY", type: "", editable: false };
  const press = (code: string, key = "", more: Partial<{ ctrlKey: boolean; metaKey: boolean; altKey: boolean }> = {}) => ({
    code,
    key,
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    ...more,
  });

  it("every key of the table has its action", () => {
    expect(actionOf(press("Space", " "), body)).toEqual({ type: "toggle" });
    expect(actionOf(press("Digit1", "1"), body)).toEqual({ type: "speed", index: 0 });
    expect(actionOf(press("Digit5", "5"), body)).toEqual({ type: "speed", index: 4 });
    expect(actionOf(press("Numpad3", "3"), body)).toEqual({ type: "speed", index: 2 });
    expect(actionOf(press("Digit6", "6"), body)).toBeNull();
    expect(actionOf(press("KeyR", "r"), body)).toEqual({ type: "rock" });
    expect(actionOf(press("KeyC", "c"), body)).toEqual({ type: "camera" });
    expect(actionOf(press("KeyN", "n"), body)).toEqual({ type: "next" });
    expect(actionOf(press("KeyF", "f"), body)).toEqual({ type: "present" });
    expect(actionOf(press("Escape", "Escape"), body)).toEqual({ type: "leave" });
    expect(actionOf(press("Slash", "?"), body)).toEqual({ type: "help" });
    expect(actionOf(press("Slash", "/"), body)).toBeNull();
    expect(actionOf(press("KeyX", "x"), body)).toBeNull();
  });

  it("keys are told by their place: a keyboard that writes Korean works too", () => {
    expect(actionOf(press("KeyR", "ㄱ"), body)).toEqual({ type: "rock" });
    expect(actionOf(press("KeyF", "ㄹ"), body)).toEqual({ type: "present" });
  });

  it("keys are not listened to where they are text, and not with a modifier", () => {
    const number = { tag: "INPUT", type: "number", editable: false };
    const text = { tag: "INPUT", type: "text", editable: false };
    for (const place of [number, text, { tag: "TEXTAREA", type: "", editable: false }, { tag: "SELECT", type: "", editable: false }, { tag: "DIV", type: "", editable: true }]) {
      expect(isEntry(place)).toBe(true);
      expect(actionOf(press("KeyR", "r"), place)).toBeNull();
      expect(actionOf(press("Digit1", "1"), place)).toBeNull();
      expect(actionOf(press("Space", " "), place)).toBeNull();
      expect(actionOf(press("Escape", "Escape"), place)).toEqual({ type: "leave" });
    }
    expect(actionOf(press("KeyR", "r", { ctrlKey: true }), body)).toBeNull(); // reload
    expect(actionOf(press("KeyF", "f", { metaKey: true }), body)).toBeNull();
    // A check box and a slider keep the space bar; the other keys work on them.
    const check = { tag: "INPUT", type: "checkbox", editable: false };
    const slider = { tag: "INPUT", type: "range", editable: false };
    expect(isEntry(check)).toBe(false);
    expect(actionOf(press("Space", " "), check)).toBeNull();
    expect(actionOf(press("Space", " "), slider)).toBeNull();
    expect(actionOf(press("KeyC", "c"), check)).toEqual({ type: "camera" });
    expect(actionOf(press("Space", " "), { tag: "BUTTON", type: "", editable: false })).toEqual({ type: "toggle" });
  });

  it("choices go round", () => {
    expect(cycle(["hidden", "drilled", "all"], "hidden")).toBe("drilled");
    expect(cycle(["hidden", "drilled", "all"], "all")).toBe("hidden");
  });

  it("the caption takes the newest event that is news; rock events only when asked", () => {
    const lines = [
      { key: 1, kind: "event", type: "collar" },
      { key: 2, kind: "command", type: "stop" },
      { key: 3, kind: "event", type: "rod_change" },
      { key: 4, kind: "truth", type: "unit_boundary" },
      { key: 5, kind: "command", type: "set" },
    ];
    expect(newestAfter(lines, 0, ["event"])?.type).toBe("rod_change");
    expect(newestAfter(lines, 0, ["event", "truth"])?.type).toBe("unit_boundary");
    expect(newestAfter(lines, 3, ["event"])).toBeNull();
    expect(newestAfter(lines, 3, ["event", "truth"])?.type).toBe("unit_boundary");
    expect(newestAfter(lines, 5, ["event", "truth"])).toBeNull();
  });
});
