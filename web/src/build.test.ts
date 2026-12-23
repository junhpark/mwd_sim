import { describe, expect, it } from "vitest";

import { buildLabel } from "./build";

describe("buildLabel", () => {
  it("joins the version and the commit", () => {
    expect(buildLabel({ version: "0.5.0", commit: "1a2b3c4" })).toBe("0.5.0 · 1a2b3c4");
  });
  it("leaves out what is not known", () => {
    expect(buildLabel({ version: "0.5.0", commit: "" })).toBe("0.5.0");
    expect(buildLabel({ version: "", commit: "" })).toBe("");
  });
});
