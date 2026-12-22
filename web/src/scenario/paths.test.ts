import { describe, expect, it } from "vitest";

import {
  editList,
  freshKey,
  getAt,
  moved,
  parseNumber,
  parseNumbers,
  problemsAt,
  problemsElsewhere,
  renameKey,
  setAt,
  type Tree,
  treePath,
} from "./paths";

const TREE: Tree = {
  name: "x",
  geology: { grid: { size_m: [20, 12, 16] }, units: { soft: { ucs_mean_mpa: 40 }, hard: { ucs_mean_mpa: 170 } } },
  equipment: [{ config_id: "R1-A", control: { rpm: 90 } }],
};

describe("paths of a scenario", () => {
  it("reads values by path", () => {
    expect(getAt(TREE, "name")).toBe("x");
    expect(getAt(TREE, "geology.grid.size_m.2")).toBe(16);
    expect(getAt(TREE, "equipment.0.control.rpm")).toBe(90);
    expect(getAt(TREE, "equipment.3.control.rpm")).toBeUndefined();
    expect(getAt(TREE, "name.too.deep")).toBeUndefined();
    expect(getAt(TREE, "")).toBe(TREE);
  });

  it("writes a new tree and leaves the old one alone", () => {
    const next = setAt(TREE, "equipment.0.control.rpm", 120);
    expect(getAt(next, "equipment.0.control.rpm")).toBe(120);
    expect(getAt(TREE, "equipment.0.control.rpm")).toBe(90);
    expect(next.geology).toBe(TREE.geology); // untouched branches are shared
    expect(getAt(setAt(TREE, "geology.grid.size_m.1", 30), "geology.grid.size_m")).toEqual([20, 30, 16]);
  });

  it("makes the mappings and lists on the way", () => {
    const next = setAt(TREE, "effects.collar.enabled", false);
    expect(next.effects).toEqual({ collar: { enabled: false } });
    expect(setAt({}, "geology.features.0.type", "void")).toEqual({ geology: { features: [{ type: "void" }] } });
  });

  it("removes a key or a list item on undefined", () => {
    const next = setAt(TREE, "equipment.0.control.rpm", undefined);
    expect(getAt(next, "equipment.0.control")).toEqual({});
    expect(getAt(setAt(TREE, "geology.grid.size_m.0", undefined), "geology.grid.size_m")).toEqual([12, 16]);
  });

  it("edits and reorders lists", () => {
    const next = editList(TREE, "geology.layering.sequence", (list) => [...list, { unit: "soft" }]);
    expect(getAt(next, "geology.layering.sequence")).toEqual([{ unit: "soft" }]);
    expect(moved([1, 2, 3], 0, 1)).toEqual([2, 1, 3]);
    expect(moved([1, 2, 3], 2, -2)).toEqual([3, 1, 2]);
    expect(moved([1, 2, 3], 2, 1)).toEqual([1, 2, 3]);
  });

  it("renames a key in place and finds a free name", () => {
    const units = getAt(TREE, "geology.units") as Tree;
    expect(Object.keys(renameKey(units, "soft", "weak"))).toEqual(["weak", "hard"]);
    expect(renameKey(units, "soft", "hard")).toBe(units); // taken
    expect(renameKey(units, "none", "x")).toBe(units);
    expect(freshKey(units, "unit")).toBe("unit_1");
    expect(freshKey({ unit_1: 0 }, "unit")).toBe("unit_2");
  });
});

describe("problems of a scenario", () => {
  const problems = [
    { loc: "pattern.bench_grid.rows", msg: "a" },
    { loc: "geology.features.0.void.radii_m.2", msg: "b" },
    { loc: "equipment.0.control.rpm", msg: "c" },
    { loc: "equipment.0", msg: "d" },
    { loc: "", msg: "e" },
  ];

  it("drops the member name of a tagged union from the path", () => {
    expect(treePath("pattern.bench_grid.rows")).toBe("pattern.rows");
    expect(treePath("pattern.fan")).toBe("pattern");
    expect(treePath("geology.features.0.void.radii_m.2")).toBe("geology.features.0.radii_m.2");
    expect(treePath("effects.injections.1.supply_drop.factor")).toBe("effects.injections.1.factor");
    expect(treePath("equipment.0.control.rpm")).toBe("equipment.0.control.rpm");
  });

  it("finds the problems of an input and those that no input shows", () => {
    expect(problemsAt(problems, "pattern.rows").map((p) => p.msg)).toEqual(["a"]);
    expect(problemsAt(problems, "geology.features.0.radii_m").map((p) => p.msg)).toEqual(["b"]);
    expect(problemsAt(problems, "equipment.0.control.rp")).toEqual([]);
    const shown = ["pattern.rows", "geology.features.0.radii_m", "equipment.0.control.rpm"];
    expect(problemsElsewhere(problems, shown).map((p) => p.msg)).toEqual(["d", "e"]);
  });
});

describe("text of inputs", () => {
  it("reads a number, an empty input and text that is no number", () => {
    expect(parseNumber(" 12.5 ")).toBe(12.5);
    expect(parseNumber("-3e2")).toBe(-300);
    expect(parseNumber("")).toBeUndefined();
    expect(parseNumber("abc")).toBeNull();
    expect(parseNumbers("0, 15 30")).toEqual([0, 15, 30]);
    expect(parseNumbers("0, x")).toBeNull();
    expect(parseNumbers("")).toEqual([]);
  });
});
