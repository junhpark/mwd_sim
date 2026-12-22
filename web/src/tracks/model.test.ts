import { describe, expect, it } from "vitest";

import type { Meta } from "../api/client";
import { boxAt, frameSize, inSpan, layoutTracks, SIZES } from "./layout";
import {
  type BandTrack,
  type CurveTrack,
  depthTracks,
  type EventTrack,
  type HoleTables,
  type QualityTrack,
  readings,
  rowAt,
  segmentAt,
  timeTracks,
} from "./model";
import { duration, mdAt, pathFromIntervals, pathFromSamples, timeAt } from "./playback";

const channel = (name: string, display_unit: string, factor: number, meaning: string) => ({
  name,
  unit: "",
  kind: "sensor",
  meaning,
  display_unit,
  factor,
  offset: 0,
});

const meta = {
  package: "mwd-sim",
  version: "0",
  contract_version: "1",
  channels: [
    channel("rop_m_s", "m/min", 60, "신규 관입률"),
    channel("p_feed_A", "bar", 1e-5, "피드 공급압"),
    channel("rpm", "rpm", 1, "헤드 회전수"),
    channel("wob_N", "kN", 1e-3, "유효 비트 축력"),
  ],
  quality_bits: [
    { bit: 4, name: "non_drilling", meaning: "비굴진", set_by: "logger" },
    { bit: 16, name: "saturated", meaning: "포화", set_by: "logger" },
  ],
  states: [],
  event_types: [],
  truth_event_types: [],
  tracks: {
    depth: [
      { channel: "rop_m_s", label: "", command: null, truth: "rop_true_m_s" },
      { channel: "p_perc", label: "", command: null, truth: null },
      { channel: "p_feed_A", label: "", command: "feed_cmd", truth: null },
      { channel: "wob_N", label: "", command: null, truth: "wob_true_N" },
    ],
    time: [
      { channel: "p_feed_A", label: "", command: "feed_cmd", truth: null },
      { channel: "rpm", label: "", command: "rpm_cmd", truth: null },
      { channel: "rop_m_s", label: "", command: null, truth: "rop_true_m_s" },
    ],
    colors: {
      measured: "#257de0",
      truth: "#191919",
      command: "#191919",
      bottom: "#f47230",
      ink: "#191919",
      ink_secondary: "#666666",
      grid: "#e7e7e7",
      axis: "#c2c2c2",
      surface: "#ffffff",
      void: "#c2c2c2",
      sequential: ["#cce3fd", "#0e3d7e"],
      categorical: ["#257de0", "#f47230", "#00b894", "#f2a600"],
      state_drill: "#9dc8f7",
      state_new_depth: "#cce3fd",
      state_other: "#e7e7e7",
    },
    new_depth_states: ["COLLAR", "LIMIT", "REAM"],
  },
} as unknown as Meta;

const labels = {
  lithology: "암종(정답)",
  state: "상태",
  stateTrue: "상태(정답)",
  events: "사건",
  quality: "품질",
  depth: "비트 깊이",
  measured: "측정",
  truth: "정답",
};

const tables: HoleTables = {
  interval: {
    columns: {
      pass_id: [1, 1, 1, 1],
      from_md_m: [0, 0.5, 1.0, 1.5],
      to_md_m: [0.5, 1.0, 1.5, 2.0],
      rop_m_s: [0.01, 0.02, null, 0.02],
      p_perc: [null, null, null, null], // a channel that this rig does not have
      p_feed_A: [10e6, 12e6, 12e6, 12e6],
      wob_N: [50e3, 60e3, 60e3, 60e3],
      state_main: ["COLLAR", "DRILL", "ROD_CHANGE", "DRILL"],
      quality: [0, 0, 4, 16],
    },
    truth: {
      unit_id: [0, 0, 1, 1],
      unit_name: ["soft", "soft", "hard", "hard"],
      rop_true_m_s: [0.011, 0.021, 0.0, 0.019],
      wob_true_N: [51e3, 61e3, 0, 59e3],
      ucs_MPa: [40, 42, 170, 165],
    },
  },
  events: {
    columns: {
      type: ["collar", "rod_change"],
      t_start_s: [1, 60],
      t_end_s: [20, 90],
      md_start_m: [0, 1.0],
      md_end_m: [0.5, 1.0],
      result: [null, "rod_added"],
    },
    truth: { type: ["unit_boundary"], md_start_m: [1.0], md_end_m: [1.0], cause: [null] },
  },
  sample: {
    columns: {
      pass_id: [1, 1, 1, 1, 1],
      t_s: [0, 10, 20, 30, 40],
      md_m: [0, 0.5, 1.0, 1.0, 1.5],
      bottom_m: [0, 0.5, 1.0, 1.0, 1.5],
      state: ["COLLAR", "DRILL", "ROD_CHANGE", "ROD_CHANGE", "DRILL"],
      p_feed_A: [10e6, 12e6, 0, 0, 12e6],
      feed_cmd: [11e6, 12e6, 12e6, 12e6, 12e6],
      rpm: [80, 90, 0, 0, 90],
      rpm_cmd: [90, 90, 90, 90, 90],
      rop_m_s: [0.01, 0.02, 0, 0, 0.02],
      quality: [0, 0, 4, 4, 0],
    },
    truth: {
      x_bit_m: [0, 0.5, 1.0, 0.8, 1.5],
      h_bottom_m: [0, 0.5, 1.0, 1.0, 1.5],
      state_true: ["COLLAR", "DRILL", "ROD_CHANGE", "ROD_CHANGE", "DRILL"],
      rop_true_m_s: [0.011, 0.021, 0, 0, 0.019],
    },
  },
};

const options = { axis: "depth" as const, truth: false, prediction: false, meta, labels };
const keys = (set: { tracks: { key: string }[] }) => set.tracks.map((t) => t.key);

describe("depthTracks", () => {
  it("follows the track order of the server and skips channels without values", () => {
    const set = depthTracks(tables, options);
    expect(keys(set)).toEqual(["rop_m_s", "p_feed_A", "wob_N", "state", "events", "quality"]);
    expect(set.extent).toEqual([0, 2]);
    const rop = set.tracks[0] as CurveTrack;
    expect(rop.title).toBe("신규 관입률");
    expect(rop.unit).toBe("m/min");
    expect(rop.series.map((s) => s.role)).toEqual(["measured"]);
    expect(rop.series[0]!.values[0]).toBeCloseTo(0.6); // 0.01 m/s in m/min
    expect(Number.isNaN(rop.series[0]!.values[2]!)).toBe(true); // a blank stays a blank
    expect((set.tracks[1] as CurveTrack).series[0]!.values[1]).toBeCloseTo(120); // bar
  });

  it("without the truth switch, nothing of the truth tables is in the tracks", () => {
    const set = depthTracks(tables, options);
    expect(keys(set)).not.toContain("lithology");
    for (const track of set.tracks) {
      if (track.type === "curve") expect(track.series.every((s) => s.role !== "truth")).toBe(true);
      if (track.type === "events") expect(track.items.every((item) => !item.truth)).toBe(true);
    }
  });

  it("with the truth switch, adds the rock column, the true curves and truth events", () => {
    const set = depthTracks(tables, { ...options, truth: true });
    expect(keys(set)[0]).toBe("lithology");
    const rock = set.tracks[0] as BandTrack;
    expect(rock.lanes[0]!.segments).toEqual([
      { from: 0, to: 1, name: "soft", color: "#257de0" },
      { from: 1, to: 2, name: "hard", color: "#f47230" },
    ]);
    const rop = set.tracks[1] as CurveTrack;
    expect(rop.series.map((s) => s.name)).toEqual(["rop_m_s", "rop_true_m_s"]);
    expect(rop.series[1]!.values[1]).toBeCloseTo(1.26);
    const events = set.tracks.find((t) => t.type === "events") as EventTrack;
    expect(events.items.map((i) => [i.type, i.truth])).toEqual([
      ["collar", false],
      ["rod_change", false],
      ["unit_boundary", true],
    ]);
    expect(events.items[1]!.note).toBe("rod_added");
  });

  it("groups states and quality bits into stretches", () => {
    const set = depthTracks(tables, options);
    const state = set.tracks.find((t) => t.key === "state") as BandTrack;
    expect(state.lanes[0]!.segments.map((s) => [s.name, s.from, s.to, s.color])).toEqual([
      ["COLLAR", 0, 0.5, "#cce3fd"],
      ["DRILL", 0.5, 1, "#9dc8f7"],
      ["ROD_CHANGE", 1, 1.5, "#e7e7e7"],
      ["DRILL", 1.5, 2, "#9dc8f7"],
    ]);
    const quality = set.tracks.find((t) => t.type === "quality") as QualityTrack;
    expect(quality.lanes.map((l) => [l.bit.name, l.segments])).toEqual([
      ["non_drilling", [[1, 1.5]]],
      ["saturated", [[1.5, 2]]],
    ]);
  });

  it("lays a prediction over its track, or gives it a track of its own", () => {
    const prediction = {
      columns: {
        model_id: ["m1", "m1", "m1"],
        pass_id: [1, 1, 1],
        from_md_m: [0, 1, 0],
        to_md_m: [1, 2, 1],
        target: ["ucs_MPa", "ucs_MPa", "rop_m_s"],
        value: [45, null, 0.02],
        lower: [35, null, null],
        upper: [55, null, null],
        withheld_reason: [null, "out_of_range", null],
      },
    };
    const off = depthTracks({ ...tables, prediction }, options);
    expect(keys(off)).not.toContain("prediction:ucs_MPa");
    const on = depthTracks({ ...tables, prediction }, { ...options, prediction: true });
    expect(keys(on)).toContain("prediction:ucs_MPa");
    const rop = on.tracks[0] as CurveTrack;
    expect(rop.series.map((s) => s.role)).toEqual(["measured", "prediction"]);
    const ucs = on.tracks.find((t) => t.key === "prediction:ucs_MPa") as CurveTrack;
    expect(ucs.series.map((s) => s.role)).toEqual(["prediction"]); // no truth: it is off
    expect(ucs.domain[0]).toBeLessThanOrEqual(35);
    expect(ucs.domain[1]).toBeGreaterThanOrEqual(55);
    expect(readings(ucs, 1.5)[0]).toMatchObject({ role: "prediction", note: "out_of_range" });
    expect(readings(ucs, 0.5)[0]!.value).toBe(45);
    const both = depthTracks({ ...tables, prediction }, { ...options, prediction: true, truth: true });
    const withTruth = both.tracks.find((t) => t.key === "prediction:ucs_MPa") as CurveTrack;
    expect(withTruth.series.map((s) => s.role)).toEqual(["truth", "prediction"]);
  });

  it("reads the values under the crosshair", () => {
    const set = depthTracks(tables, { ...options, truth: true });
    const rop = set.tracks[1] as CurveTrack;
    const at = readings(rop, 0.7);
    expect(at[0]).toMatchObject({ role: "measured", name: "rop_m_s" });
    expect(at[0]!.value).toBeCloseTo(1.2);
    expect(Number.isNaN(readings(rop, 1.2)[0]!.value)).toBe(true); // the blank interval
    expect(Number.isNaN(readings(rop, 9)[0]!.value)).toBe(true); // outside the hole
    expect(rowAt(rop.series[0]!.geometry, 1.7)).toBe(3);
    const rock = set.tracks[0] as BandTrack;
    expect(segmentAt(rock.lanes[0]!.segments, 1.2)?.name).toBe("hard");
    expect(segmentAt(rock.lanes[0]!.segments, 5)).toBeNull();
  });
});

describe("timeTracks", () => {
  const timeOptions = { ...options, axis: "time" as const };
  it("stacks events, states, depth and the channels with their commands", () => {
    const set = timeTracks(tables, timeOptions);
    expect(keys(set)).toEqual(["events", "state", "depth", "p_feed_A", "rpm", "rop_m_s", "quality"]);
    expect(set.extent).toEqual([0, 40]);
    const feed = set.tracks[3] as CurveTrack;
    expect(feed.series.map((s) => [s.role, s.name])).toEqual([
      ["measured", "p_feed_A"],
      ["command", "feed_cmd"],
    ]);
    expect(feed.series[1]!.values[0]).toBeCloseTo(110); // the command in bar as well
    const depth = set.tracks[2] as CurveTrack;
    expect(depth.reversed).toBe(true);
    expect(depth.domain[0]).toBe(0);
    expect(depth.series.map((s) => s.role)).toEqual(["measured", "bottom"]);
    const state = set.tracks[1] as BandTrack;
    expect(state.lanes).toHaveLength(1);
    expect(state.lanes[0]!.segments.map((s) => [s.name, s.from, s.to])).toEqual([
      ["COLLAR", 0, 10],
      ["DRILL", 10, 20],
      ["ROD_CHANGE", 20, 40],
      ["DRILL", 40, 40],
    ]);
    const events = set.tracks[0] as EventTrack;
    expect(events.items.map((i) => [i.type, i.from, i.to])).toEqual([
      ["collar", 1, 20],
      ["rod_change", 60, 90],
    ]);
  });

  it("adds the true state, positions and curves only with the truth switch", () => {
    const set = timeTracks(tables, { ...timeOptions, truth: true });
    const state = set.tracks[1] as BandTrack;
    expect(state.lanes.map((l) => [l.label, l.truth])).toEqual([
      ["측정", false],
      ["정답", true],
    ]);
    const depth = set.tracks[2] as CurveTrack;
    expect(depth.series.map((s) => s.name)).toEqual(["md_m", "bottom_m", "x_bit_m", "h_bottom_m"]);
    expect(readings(set.tracks[5] as CurveTrack, 12)[1]).toMatchObject({ role: "truth" });
  });

  it("is empty for a hole without a time log", () => {
    const set = timeTracks({ interval: tables.interval }, timeOptions);
    expect(set.tracks).toEqual([]);
    expect(set.rows).toBe(0);
  });
});

describe("layoutTracks", () => {
  it("puts depth tracks side by side below a header", () => {
    const set = depthTracks(tables, { ...options, truth: true });
    const layout = layoutTracks(set.tracks, "depth", 1000, 600);
    expect(layout.boxes).toHaveLength(set.tracks.length);
    expect(layout.width).toBe(1000);
    expect(layout.span).toEqual([SIZES.depth.header, 600 - SIZES.depth.bottom]);
    for (let i = 1; i < layout.boxes.length; i++) {
      const previous = layout.boxes[i - 1]!.plot;
      const current = layout.boxes[i]!.plot;
      expect(current.x).toBe(previous.x + previous.w + SIZES.depth.gap);
      expect(current.y).toBe(previous.y);
    }
    const last = layout.boxes[layout.boxes.length - 1]!.plot;
    expect(last.x + last.w).toBeLessThanOrEqual(1000);
    const curves = layout.boxes.filter((b) => b.track.type === "curve").map((b) => b.plot.w);
    expect(new Set(curves).size).toBe(1); // curve tracks share the free width equally
    expect(boxAt(layout, layout.boxes[1]!.plot.x + 5, 300)?.track.key).toBe("rop_m_s");
    expect(boxAt(layout, 5, 300)).toBeNull();
    expect(inSpan(layout, layout.boxes[1]!.plot.x + 5, 300)).toBe(true);
    expect(inSpan(layout, layout.boxes[1]!.plot.x + 5, 10)).toBe(false);
  });

  it("fits in a frame whose size ends on a fraction of a pixel", () => {
    // Frames as a display scale of 125% and 150% gives them. A layout of 1350 px in a
    // frame of 1349.6 px brings scrollbars, and with them a frame that never settles.
    const depth = depthTracks(tables, { ...options, truth: true });
    const time = timeTracks(tables, { ...options, axis: "time", truth: true });
    for (const box of [
      { width: 1349.6, height: 1100.4 },
      { width: 1328.667, height: 1101.167 },
      { width: 1400, height: 1106.8 },
    ]) {
      const size = frameSize(box);
      expect(size).toEqual({ w: Math.floor(box.width), h: Math.floor(box.height) });
      for (const layout of [
        layoutTracks(depth.tracks, "depth", size.w, size.h),
        layoutTracks(time.tracks, "time", size.w, size.h),
      ]) {
        expect(layout.width).toBeLessThanOrEqual(box.width);
        expect(layout.height).toBeLessThanOrEqual(box.height);
      }
    }
  });

  it("grows wider than the frame when the tracks do not fit", () => {
    const set = depthTracks(tables, options);
    const layout = layoutTracks(set.tracks, "depth", 300, 400);
    expect(layout.width).toBeGreaterThan(300);
    for (const box of layout.boxes) {
      if (box.track.type === "curve") expect(box.plot.w).toBe(SIZES.depth.curveMin);
    }
  });

  it("stacks time tracks above the time axis", () => {
    const set = timeTracks(tables, { ...options, axis: "time", truth: true });
    const layout = layoutTracks(set.tracks, "time", 1200, 700);
    expect(layout.span).toEqual([SIZES.time.header, 1200 - SIZES.time.right]);
    for (let i = 1; i < layout.boxes.length; i++) {
      const previous = layout.boxes[i - 1]!.plot;
      const current = layout.boxes[i]!.plot;
      expect(current.y).toBe(previous.y + previous.h + SIZES.time.gap);
      expect(current.x).toBe(SIZES.time.header);
    }
    const state = layout.boxes.find((b) => b.track.key === "state")!;
    expect(state.plot.h).toBe(2 * SIZES.time.bandLane); // measured and true state
    expect(layout.scale.y + layout.scale.h).toBeLessThanOrEqual(layout.height);
  });
});

describe("playback path", () => {
  it("follows the depth sensor of the time log", () => {
    const path = pathFromSamples(tables.sample!.columns)!;
    expect(duration(path)).toEqual([0, 40]);
    expect(mdAt(path, 5)).toBeCloseTo(0.25);
    expect(mdAt(path, 25)).toBe(1.0); // waiting at a rod change
    expect(mdAt(path, -3)).toBe(0);
    expect(mdAt(path, 99)).toBe(1.5);
    expect(timeAt(path, 0.25)).toBeCloseTo(5);
    expect(timeAt(path, 1.25)).toBeCloseTo(35);
    expect(timeAt(path, 99)).toBe(40);
  });

  it("uses the time per interval of a depth log, or a second each without it", () => {
    const timed = pathFromIntervals({
      pass_id: [1, 1, 2],
      from_md_m: [0, 0.5, 0],
      to_md_m: [0.5, 1.0, 0.5],
      t_total_s: [20, 10, 5],
    })!;
    expect(Array.from(timed.t)).toEqual([0, 20, 30]); // the second pass is left out
    expect(mdAt(timed, 10)).toBeCloseTo(0.25);
    const plain = pathFromIntervals({ from_md_m: [0, 0.5], to_md_m: [0.5, 1.0] })!;
    expect(Array.from(plain.t)).toEqual([0, 1, 2]);
    expect(mdAt(plain, 1.5)).toBeCloseTo(0.75);
    expect(pathFromIntervals({})).toBeNull();
    expect(pathFromSamples({ t_s: [0] })).toBeNull();
  });
});
