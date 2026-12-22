import { describe, expect, it } from "vitest";

import {
  barShares,
  changeText,
  draftsOf,
  freshName,
  parseValue,
  problemsOf,
  showValue,
  variantsOf,
} from "./model";

describe("values of a change", () => {
  it("reads numbers, switches, lists and text", () => {
    expect(parseValue(" 0.8 ")).toBe(0.8);
    expect(parseValue("true")).toBe(true);
    expect(parseValue("false")).toBe(false);
    expect(parseValue("const_rop")).toBe("const_rop");
    expect(parseValue("[1, 2]")).toEqual([1, 2]);
    expect(parseValue('{"a": 1}')).toEqual({ a: 1 });
    expect(parseValue("[1,")).toBe("[1,");
    expect(parseValue("")).toBe("");
  });

  it("shows a value the way it is typed", () => {
    for (const value of [0.8, true, "const_rop", [1, 2], { a: 1 }]) {
      expect(parseValue(showValue(value))).toEqual(value);
    }
  });
});

describe("drafts", () => {
  const variants = [
    { name: "const_rop", changes: { "equipment.0.control.mode": "const_rop", "equipment.0.control.rop_m_per_min": 0.8 } },
  ];

  it("go to the form and back", () => {
    const drafts = draftsOf(variants);
    expect(drafts[0]!.changes[1]).toEqual({ path: "equipment.0.control.rop_m_per_min", value: "0.8" });
    expect(variantsOf(drafts)).toEqual(variants);
    expect(problemsOf(drafts)).toEqual([null]);
  });

  it("are checked before they are sent", () => {
    const change = { path: "equipment.0.control.rpm", value: "80" };
    const problem = (draft: { name: string; changes: { path: string; value: string }[] }) => problemsOf([draft])[0];
    expect(problem({ name: "", changes: [change] })).toBe("name");
    expect(problem({ name: "two words", changes: [change] })).toBe("name");
    expect(problem({ name: "base", changes: [change] })).toBe("base");
    expect(problem({ name: "v", changes: [] })).toBe("empty");
    expect(problem({ name: "v", changes: [{ path: " ", value: "1" }] })).toBe("path");
    expect(problem({ name: "v", changes: [change, change] })).toBe("path");
    expect(problem({ name: "v", changes: [{ path: "geology.layering.dip_deg", value: "3" }] })).toBe("fixed");
    expect(problem({ name: "v", changes: [{ path: "seeds.geology", value: "3" }] })).toBe("fixed");
    expect(problem({ name: "v", changes: [{ path: "equipment.0.control.rpm", value: "" }] })).toBe("value");
    expect(problemsOf([{ name: "v", changes: [change] }, { name: "v", changes: [change] }])).toEqual([null, "repeated"]);
  });

  it("get a name that is free", () => {
    expect(freshName([])).toBe("variant_1");
    expect(freshName(["variant_2"])).toBe("variant_3");
    expect(freshName(["a", "variant_3"])).toBe("variant_4");
  });
});

describe("display", () => {
  it("shortens the path of a change", () => {
    expect(changeText("equipment.0.control.mode", "const_rop")).toBe("control.mode = const_rop");
    expect(changeText("name", "x")).toBe("name = x");
  });

  it("scales the bars to the longest", () => {
    expect(barShares([10, 5, null, 0])).toEqual([1, 0.5, 0, 0]);
    expect(barShares([null, null])).toEqual([0, 0]);
    expect(barShares([])).toEqual([]);
  });
});
