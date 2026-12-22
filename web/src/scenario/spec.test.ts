import { describe, expect, it } from "vitest";

import { gridMiddle, newFeature, newPattern, unitOf } from "./spec";

describe("scenario form", () => {
  it("reads the unit of a field from its name", () => {
    expect(unitOf("ucs_mean_mpa")).toBe("MPa");
    expect(unitOf("rop_m_per_min")).toBe("m/min");
    expect(unitOf("hole_length_m")).toBe("m");
    expect(unitOf("dip_deg")).toBe("°");
    expect(unitOf("feed_pressure_bar")).toBe("bar");
    expect(unitOf("rpm")).toBe("rpm");
    expect(unitOf("time_s")).toBe("s");
    expect(unitOf("rows")).toBe("");
    expect(unitOf("ucs_cv")).toBe("");
  });

  it("puts a new structure in the middle of the grid", () => {
    const geology = { grid: { origin_m: [0, 0, 0], size_m: [20, 12, 16] }, units: { soft: {}, hard: {} } };
    expect(gridMiddle(geology)).toEqual([10, 6, 8]);
    expect(newFeature("void", geology)).toEqual({ type: "void", center_m: [10, 6, 8], radii_m: [1, 1, 0.5] });
    expect(newFeature("thin_layer", geology).unit).toBe("soft");
    expect(newFeature("fracture_zone", undefined).point_m).toEqual([5, 5, 5]);
  });

  it("keeps the collar and the length when the pattern type changes", () => {
    const bench = { type: "bench_grid", first_collar_m: [7, 6, 16], hole_length_m: 15, rows: 2 };
    const fan = newPattern("fan", bench);
    expect(fan).toEqual({ type: "fan", collar_m: [7, 6, 16], angles_deg: [0, 15, 30], hole_length_m: 15 });
    const list = newPattern("hole_list", fan);
    expect(list.holes).toEqual([{ collar_m: [7, 6, 16], length_m: 15 }]);
    expect(newPattern("bench_grid", list).first_collar_m).toEqual([7, 6, 16]);
    expect(newPattern("face_parallel", undefined).hole_length_m).toBe(10);
  });
});
