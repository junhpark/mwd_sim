import { describe, expect, it } from "vitest";

import {
  apply,
  EMPTY,
  type Hello,
  type HoleInfo,
  intervalColumns,
  pushSamples,
  rockRuns,
  type Samples,
  sliderRange,
  type Status,
} from "./live";

const status: Status = {
  type: "status",
  running: false,
  speed: 1,
  hole_id: "H001",
  hole_open: true,
  end_reason: null,
  holes_done: 0,
  holes_total: 2,
  remaining: 1,
  state: "APPROACH",
  t_s: 0,
  md_m: null,
  bottom_m: 0,
  rod_count: 1,
  mode: "const_feed_force",
  settings: { rpm: null },
  planned: { rpm: 90 },
  open_events: [],
  commands: { taken: 0, dropped: 0 },
};
const hole: HoleInfo = {
  type: "hole",
  hole_id: "H001",
  index: 0,
  length_m: 3,
  collar_m: [4, 5, 16],
  theta_deg: 0,
  az_deg: 0,
};
const hello: Hello = {
  type: "hello",
  session_id: "s",
  name: "n",
  title: null,
  truth: false,
  site: {
    kind: "bench",
    bounds: { origin_m: [0, 0, 0], size_m: [20, 12, 16] },
    geometry: { floor_z_m: 1, top_z_m: 16 },
    holes: [],
  },
  rig: {
    kind: "surface",
    method: "ROTARY",
    config_id: "R1-A",
    bit_diameter_m: 0.229,
    display: { stroke_m: 10, feed_length_m: 11.6, body_m: [7, 3.4, 2.8], boom_length_m: 0 },
  },
  gauges: [],
  warning_states: [],
  warning_events: [],
  config_id: "R1-A",
  method: "ROTARY",
  channels: ["rpm"],
  sample_hz: 10,
  settings: [],
  modes: [],
  mode_targets: {},
  speeds: [1, 5, 20, "max"],
  abort_reasons: [],
  holes: [],
  hole,
  status,
  intervals: [{ from_md_m: 0, to_md_m: 0.05 }],
  events: [
    { type: "collar", source: "controller", result: "", t_start_s: 2, t_end_s: 4, md_start_m: 0, md_end_m: 0.1 },
  ],
  commands: [{ type: "set", t_s: 1, taken: true, note: "" }],
};

function samples(t: number[], rpm: (number | null)[]): Samples {
  return {
    type: "samples",
    hole_id: "H001",
    t_s: t,
    md_m: t.map(() => 0),
    bottom_m: t.map(() => 0),
    rop_m_s: t.map((value) => value / 1000),
    state: t.map(() => "DRILL"),
    quality: t.map(() => 0),
    values: { rpm },
  };
}

describe("apply", () => {
  it("starts from the hello, with events and commands in the order of their time", () => {
    const data = apply(EMPTY, hello);
    expect(data.status).toBe(status);
    expect(data.intervals).toHaveLength(1);
    expect(data.lines.map((line) => [line.kind, line.type])).toEqual([
      ["command", "set"],
      ["event", "collar"],
    ]);
  });

  it("adds samples, intervals, events and command outcomes", () => {
    let data = apply(EMPTY, hello);
    data = apply(data, samples([0.1, 0.2], [80, 81]));
    expect(data.latest).toEqual({ rop_m_s: 0.0002, rpm: 81 });
    data = apply(data, { type: "interval", interval: { from_md_m: 0.05, to_md_m: 0.1 } });
    expect(data.intervals).toHaveLength(2);
    data = apply(data, { type: "event", command: { type: "stop", t_s: 5, taken: false, note: "not drilling" } });
    const last = data.lines[data.lines.length - 1]!;
    expect([last.kind, last.type, last.taken, last.text]).toEqual(["command", "stop", false, "not drilling"]);
    expect(new Set(data.lines.map((line) => line.key)).size).toBe(data.lines.length);
    data = apply(data, { type: "error", code: "invalid_request", message: "no" });
    expect(data.error).toBe("no");
  });

  it("starts the log again with a new hole and keeps the run id of the end", () => {
    let data = apply(apply(EMPTY, hello), samples([1], [80]));
    data = apply(data, { type: "hole_done", hole_id: "H001", end_reason: "planned_depth", t_s: 9, bottom_m: 3, remaining: 1 });
    expect(data.done?.end_reason).toBe("planned_depth");
    data = apply(data, { ...hole, hole_id: "H002", index: 1 });
    expect([data.intervals, data.lines, data.recent.t, data.done]).toEqual([[], [], [], null]);
    expect(apply(data, { type: "finished", run_id: "r-1" }).runId).toBe("r-1");
  });
});

describe("pushSamples", () => {
  it("keeps the log when the hole in progress comes again with its rock", () => {
    let data = apply(EMPTY, hello);
    data = apply(data, { type: "interval", interval: { from_md_m: 0, to_md_m: 0.1 } });
    const rows = data.intervals.length;
    expect(rows).toBeGreaterThan(0);
    const rock = { md_m: [0.5], unit_id: [0], is_void: [false], units: ["soft"], marks: [] };
    data = apply(data, { type: "truth", on: true });
    data = apply(data, { ...hole, truth: rock });
    expect(data.hole?.truth).toEqual(rock);
    expect(data.intervals).toHaveLength(rows);
    // Another hole starts the log again.
    data = apply(data, { ...hole, hole_id: "H002", index: 1 });
    expect(data.intervals).toHaveLength(0);
  });

  it("keeps the last window of simulated time", () => {
    let recent = pushSamples({ t: [], series: {} }, samples([0, 10, 20], [1, 2, 3]), 25);
    recent = pushSamples(recent, samples([30, 40], [4, null]), 25);
    expect(recent.t).toEqual([20, 30, 40]);
    expect(recent.series.rpm).toEqual([3, 4, null]);
    expect(recent.series.rop_m_s).toEqual([0.02, 0.03, 0.04]);
  });

  it("pads a series that starts late", () => {
    const first = samples([0, 1], [5, 6]);
    const recent = pushSamples({ t: [0], series: {} }, first);
    expect(recent.series.rpm).toEqual([null, 5, 6]);
  });
});

describe("helpers", () => {
  it("turns intervals into columns", () => {
    expect(intervalColumns([{ a: 1, b: "x" }, { a: 2, b: null }])).toEqual({ a: [1, 2], b: ["x", null] });
    expect(intervalColumns([])).toEqual({});
  });

  it("joins the rock samples of a hole into runs", () => {
    const truth = { md_m: [0.5, 1.5, 2.5, 3.5], unit_id: [2, 2, 1, 1], is_void: [false, false, true, false], units: [], marks: [] };
    expect(rockRuns(truth, 4)).toEqual([
      { from: 0, to: 2, unit: 2, open: false },
      { from: 2, to: 3, unit: 1, open: true },
      { from: 3, to: 4, unit: 1, open: false },
    ]);
  });

  it("gives a slider its range from the limits", () => {
    expect(sliderRange({ name: "rpm", unit: "rpm", low: 75, high: 120 }, 90)).toEqual({ min: 75, max: 120, step: 1 });
    expect(sliderRange({ name: "x", unit: "bar", low: 0, high: 30 }, 10)).toEqual({ min: 0.1, max: 30, step: 0.1 });
    expect(sliderRange({ name: "x", unit: "bar", low: 0, high: null }, 40).max).toBe(80);
  });
});
