// What the scenario form knows about fields: their unit (read from the suffix of the
// name) and what a new list item starts from. Pure.

import type { Json, Tree } from "./paths";

const SUFFIX_UNITS: [string, string][] = [
  ["_m_per_min", "m/min"],
  ["_deg_per_m", "°/m"],
  ["_kg_m3", "kg/m³"],
  ["_mpa", "MPa"],
  ["_deg", "°"],
  ["_bar", "bar"],
  ["_kn", "kN"],
  ["_nm", "N·m"],
  ["_mm", "mm"],
  ["_hz", "Hz"],
  ["_kw", "kW"],
  ["_m", "m"],
  ["_s", "s"],
];

/** Unit of a scenario field by the suffix of its name; "" if it has none. */
export function unitOf(key: string): string {
  if (key === "rpm" || key === "rpm_max") return "rpm";
  for (const [suffix, unit] of SUFFIX_UNITS) if (key.endsWith(suffix)) return unit;
  return "";
}

export type FieldKind = "num" | "int" | "vec3" | "text" | "bool" | "numbers";
export type FieldSpec = [key: string, kind: FieldKind];

export const FEATURE_FIELDS: Record<string, FieldSpec[]> = {
  fracture_zone: [
    ["point_m", "vec3"],
    ["strike_deg", "num"],
    ["dip_deg", "num"],
    ["thickness_m", "num"],
    ["ucs_factor", "num"],
    ["fracture_index", "num"],
  ],
  void: [
    ["center_m", "vec3"],
    ["radii_m", "vec3"],
  ],
  joint: [
    ["center_m", "vec3"],
    ["strike_deg", "num"],
    ["dip_deg", "num"],
    ["radius_m", "num"],
    ["aperture_m", "num"],
    ["strength_factor", "num"],
  ],
  thin_layer: [
    ["point_m", "vec3"],
    ["strike_deg", "num"],
    ["dip_deg", "num"],
    ["thickness_m", "num"],
  ],
};

export const PATTERN_FIELDS: Record<string, FieldSpec[]> = {
  bench_grid: [
    ["first_collar_m", "vec3"],
    ["rows", "int"],
    ["cols", "int"],
    ["burden_m", "num"],
    ["spacing_m", "num"],
    ["hole_length_m", "num"],
    ["theta_deg", "num"],
    ["az_deg", "num"],
    ["staggered", "bool"],
  ],
  face_parallel: [
    ["face_origin_m", "vec3"],
    ["width_m", "num"],
    ["height_m", "num"],
    ["n_horizontal", "int"],
    ["n_vertical", "int"],
    ["hole_length_m", "num"],
    ["theta_deg", "num"],
    ["az_deg", "num"],
  ],
  fan: [
    ["collar_m", "vec3"],
    ["plane_az_deg", "num"],
    ["plane_tilt_deg", "num"],
    ["angles_deg", "numbers"],
    ["hole_length_m", "num"],
  ],
  hole_list: [],
};

export const CONTROL_FIELDS = [
  "feed_force_kn",
  "feed_pressure_bar",
  "rpm",
  "percussion_pressure_bar",
  "rop_m_per_min",
  "rot_pressure_bar",
];

const vec3 = (value: Json | undefined, fallback: number[]): number[] =>
  Array.isArray(value) && value.length === 3 && value.every((v) => typeof v === "number")
    ? (value as number[])
    : fallback;

/** Middle of the rock grid of a scenario (where a new structure is put). */
export function gridMiddle(geology: Tree | undefined): number[] {
  const grid = (geology?.grid ?? {}) as Tree;
  const origin = vec3(grid.origin_m, [0, 0, 0]);
  const size = vec3(grid.size_m, [10, 10, 10]);
  return origin.map((v, k) => v + size[k]! / 2);
}

/** A new structure of a type, in the middle of the grid. */
export function newFeature(type: string, geology: Tree | undefined): Tree {
  const middle = gridMiddle(geology);
  const unit = Object.keys((geology?.units ?? {}) as Tree)[0] ?? "";
  switch (type) {
    case "void":
      return { type, center_m: middle, radii_m: [1, 1, 0.5] };
    case "joint":
      return { type, center_m: middle, strike_deg: 0, dip_deg: 60, radius_m: 3 };
    case "thin_layer":
      return { type, point_m: middle, strike_deg: 0, dip_deg: 10, thickness_m: 0.1, unit };
    default:
      return { type: "fracture_zone", point_m: middle, strike_deg: 0, dip_deg: 60, thickness_m: 1 };
  }
}

/** A pattern of another type that keeps the collar, length and attitude of the old one. */
export function newPattern(type: string, old: Tree | undefined): Tree {
  const first = Array.isArray(old?.holes) ? (old.holes[0] as Tree | undefined) : undefined;
  const collar = vec3(
    old?.first_collar_m ?? old?.face_origin_m ?? old?.collar_m ?? first?.collar_m,
    [0, 0, 0],
  );
  const found = old?.hole_length_m ?? first?.length_m;
  const length = typeof found === "number" ? found : 10;
  switch (type) {
    case "face_parallel":
      return {
        type,
        face_origin_m: collar,
        width_m: 4,
        height_m: 3,
        n_horizontal: 3,
        n_vertical: 2,
        hole_length_m: length,
      };
    case "fan":
      return { type, collar_m: collar, angles_deg: [0, 15, 30], hole_length_m: length };
    case "hole_list":
      return { type, holes: [{ collar_m: collar, length_m: length }] };
    default:
      return {
        type: "bench_grid",
        first_collar_m: collar,
        rows: 1,
        cols: 2,
        burden_m: 3,
        spacing_m: 3,
        hole_length_m: length,
      };
  }
}
