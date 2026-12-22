import { describe, expect, it } from "vitest";

import { apiUrl } from "./api/client";
import { formatDuration, formatNumber, formatTime } from "./format";

describe("formatNumber", () => {
  it("keeps significant digits and drops trailing zeros", () => {
    expect(formatNumber(1.5)).toBe("1.5");
    expect(formatNumber(123.456)).toBe("123.5");
    expect(formatNumber(0.012345, 3)).toBe("0.0123");
    expect(formatNumber(120)).toBe("120");
    expect(formatNumber(0)).toBe("0");
  });
  it("shows a blank as a dash, never as zero", () => {
    expect(formatNumber(null)).toBe("–");
    expect(formatNumber(undefined)).toBe("–");
    expect(formatNumber(Number.NaN)).toBe("–");
  });
  it("uses an exponent for very large and very small values", () => {
    expect(formatNumber(12345678)).toBe("1.235e+7");
    expect(formatNumber(0.00001234)).toBe("1.234e-5");
  });
});

describe("formatDuration and formatTime", () => {
  it("formats seconds", () => {
    expect(formatDuration(75)).toBe("1:15");
    expect(formatDuration(3723)).toBe("1:02:03");
    expect(formatDuration(null)).toBe("–");
  });
  it("formats a time stamp in local time", () => {
    expect(formatTime("2026-03-01T04:05:06")).toBe("2026-03-01 04:05");
    expect(formatTime(null)).toBe("–");
    expect(formatTime("not a date")).toBe("not a date");
  });
});

describe("apiUrl", () => {
  it("leaves out flags that are off, so truth data are asked for only on truth=1", () => {
    expect(apiUrl("/runs/a/holes/H001/interval", { truth: false })).toBe(
      "/api/runs/a/holes/H001/interval",
    );
    expect(apiUrl("/runs/a/holes/H001/interval", { truth: true })).toBe(
      "/api/runs/a/holes/H001/interval?truth=1",
    );
    expect(apiUrl("/runs/a/paths", { channel: "rop_m_s", other: null })).toBe(
      "/api/runs/a/paths?channel=rop_m_s",
    );
  });
});
