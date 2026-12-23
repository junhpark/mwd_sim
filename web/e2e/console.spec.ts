import type { Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { expect, shot, test } from "./helpers";

const WORKSPACE = path.join("e2e", ".workspace");
const drill = (page: Page) => page.getByTestId("drill");
const scene = (page: Page) => page.getByTestId("scene");
const gauge = async (page: Page, channel: string) => Number(await page.getByTestId(`gauge-${channel}`).getAttribute("data-value"));

/** Mean of a few readings of a gauge. */
async function mean(page: Page, channel: string): Promise<number> {
  const values: number[] = [];
  for (let i = 0; i < 6; i++) {
    values.push(await gauge(page, channel));
    await page.waitForTimeout(110);
  }
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

/** The CSV files below a directory, by their path in it. */
function csvFiles(root: string): Map<string, Buffer> {
  const found = new Map<string, Buffer>();
  const walk = (dir: string) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.name.endsWith(".csv")) found.set(path.relative(root, full).split(path.sep).join("/"), fs.readFileSync(full));
    }
  };
  walk(root);
  return found;
}

test("the operator's inputs are taken, shown on the gauges and kept in a record that plays back the same", async ({ page }) => {
  test.setTimeout(150_000);
  await page.goto("/");
  await page.getByTestId("site-card-drift_percussive").click();
  await page.getByTestId("site-drive-manual").click();
  await page.getByTestId("site-start").click();
  await expect(drill(page)).toHaveAttribute("data-drive", "manual");

  // The gauges are those of a top hammer; the rate is a derived value.
  await expect(page.getByTestId("gauges").locator("figure")).toHaveCount(5);
  await expect(page.getByTestId("gauge-rop_m_s")).toHaveAttribute("data-kind", "derived");
  await expect(page.getByTestId("gauge-rop_m_s")).toContainText("환산");
  await expect(page.getByTestId("gauge-p_perc")).toHaveAttribute("data-kind", "measured");
  await expect(page.getByTestId("gauge-p_perc")).not.toContainText("환산");
  await expect(page.getByTestId("plan-percussion_pressure_bar")).toContainText("계획값");

  await page.getByTestId("drill-speed-20").click();
  await expect(drill(page)).toHaveAttribute("data-state", "DRILL", { timeout: 30_000 });
  await page.getByTestId("drill-speed-5").click();
  await expect(page.getByTestId("drill-state")).toHaveText("천공 중");
  await expect(page.getByTestId("drill-warning")).toHaveAttribute("data-on", "false");
  await expect.poll(() => mean(page, "p_perc")).toBeGreaterThan(140);
  const rate = await mean(page, "rop_m_s");
  expect(rate).toBeGreaterThan(0.5);
  // The gauge and the live log show the same channel in the same unit.
  // (Both are read in one go: the values move while the hole is drilled.)
  const [text, stored] = await page.getByTestId("gauge-p_perc").evaluate((element) => [
    element.querySelector('[data-testid="value-p_perc"]')!.textContent,
    element.getAttribute("data-value"),
  ]);
  expect(text).toBe(Number(stored).toFixed(0));

  // Less percussion pressure: the command is taken, the gauge and the rate come down.
  await page.getByTestId("set-percussion_pressure_bar").fill("100");
  await expect(page.getByTestId("plan-percussion_pressure_bar")).toHaveAttribute("data-by-hand", "true");
  await expect(page.getByTestId("command-last")).toHaveAttribute("data-type", "set");
  await expect(page.getByTestId("command-last")).toHaveAttribute("data-taken", "1");
  await expect(page.getByTestId("command-count")).toContainText("받은 명령 1개");
  await expect.poll(() => mean(page, "p_perc"), { timeout: 15_000 }).toBeLessThan(110);
  await expect.poll(() => mean(page, "rop_m_s"), { timeout: 15_000 }).toBeLessThan(rate * 0.9);

  // A value outside the limits is not taken, and the limits are named.
  await page.getByTestId("set-percussion_pressure_bar").fill("999");
  await expect(page.getByTestId("problem-percussion_pressure_bar")).toContainText("받지 않았습니다: 한계는 0~220 bar입니다.");
  await expect(page.getByTestId("problem-percussion_pressure_bar")).toContainText("타격압");
  await page.waitForTimeout(600);
  await shot(page, "console_limit");
  await page.getByTestId("set-percussion_pressure_bar").blur();
  await expect(page.getByTestId("set-percussion_pressure_bar")).toHaveValue("100");
  await expect(page.getByTestId("problem-percussion_pressure_bar")).toHaveCount(0);
  await expect(page.getByTestId("command-count")).toContainText("받은 명령 1개"); // nothing was sent

  // Flush only: the lamp says so and the picture stops turning.
  await page.getByTestId("drill-speed-1").click();
  await page.getByTestId("duration").fill("5");
  await page.getByTestId("cmd-flush_only").click();
  await expect(drill(page)).toHaveAttribute("data-state", "FLUSH_ONLY");
  await expect(page.getByTestId("drill-state")).toHaveText("세척");
  await expect(scene(page)).toHaveAttribute("data-state", "FLUSH_ONLY");
  await expect(scene(page)).toHaveAttribute("data-flushing", "true");
  await expect(scene(page)).toHaveAttribute("data-rotating", "false");
  await expect(page.getByTestId("events").locator('[data-open="flush_only"]')).toBeVisible();
  await shot(page, "console_flush");
  await page.getByTestId("drill-speed-20").click();
  await expect(drill(page)).toHaveAttribute("data-state", "DRILL", { timeout: 20_000 });

  // Stop.
  await page.getByTestId("drill-speed-1").click();
  await page.getByTestId("cmd-stop").click();
  await expect(drill(page)).toHaveAttribute("data-state", "STOP");
  await expect(page.getByTestId("drill-state")).toHaveText("정지");
  await expect(scene(page)).toHaveAttribute("data-rotating", "false");
  await expect(scene(page)).toHaveAttribute("data-hammering", "false");
  await page.getByTestId("drill-speed-20").click();
  await expect(drill(page)).toHaveAttribute("data-state", "DRILL", { timeout: 20_000 });

  // Re-entry: the bit is pulled back and run in again.
  await page.getByTestId("drill-speed-1").click();
  const deep = Number(await scene(page).getAttribute("data-bit"));
  await page.getByTestId("cmd-reenter").click();
  await expect(drill(page)).toHaveAttribute("data-state", "REENTRY");
  await expect(page.getByTestId("drill-state")).toHaveText("재진입");
  await page.getByTestId("drill-speed-5").click();
  await expect.poll(async () => Number(await scene(page).getAttribute("data-bit"))).toBeLessThan(deep - 0.2);
  await page.getByTestId("drill-speed-20").click();
  await expect(drill(page)).toHaveAttribute("data-state", "DRILL", { timeout: 30_000 });

  // The hole is given up: the rods come out and the next hole waits for the operator.
  await page.getByTestId("cmd-abort").click();
  await expect(page.getByTestId("hole-over")).toContainText("H001 끝 · 중단");
  await expect(scene(page)).toHaveAttribute("data-state", "END");
  await expect(page.getByTestId("auto-next")).not.toBeChecked();
  await expect(page.getByTestId("drill-next")).toBeVisible();
  await expect(page.getByTestId("cmd-abort")).toBeDisabled();
  await expect(page.getByTestId("command-count")).toContainText("받은 명령 5개");

  // The record is kept; its scenario holds the commands.
  await page.getByTestId("drill-end").click();
  await expect(page).toHaveURL(/\/review\/drift_percussive_time-\d{8}-\d{6}-\w{4}/);
  const runId = decodeURIComponent(new URL(page.url()).pathname.split("/").pop()!);
  await expect(page.getByTestId("review")).toHaveAttribute("data-kind", "manual");
  await expect(page.getByTestId("review-name")).toContainText("직접 운전");
  // In replay the controls are off and the recorded commands show as marks.
  await page.getByTestId("review-replay").click();
  await expect(page.getByTestId("cmd-stop")).toHaveCount(0);
  const recorded = page.getByTestId("recorded").locator("li");
  await expect(recorded).toHaveCount(5);
  await expect(recorded.filter({ hasText: "받음" })).toHaveCount(5);
  await expect(page.getByTestId("recorded").locator('li[data-past="1"]')).toHaveCount(0);
  await page.getByTestId("replay-time").fill((await page.getByTestId("replay-time").getAttribute("max"))!);
  await expect(page.getByTestId("recorded").locator('li[data-past="1"]')).toHaveCount(5);
  await expect(page.getByTestId("events").locator('[data-kind="command"]')).toHaveCount(5);
  await expect(page.getByTestId("replay").getByTestId("scene")).toHaveAttribute("data-rig", "jumbo");
  const scenario = await (await page.request.get(`/api/runs/${runId}/scenario`)).text();
  expect(scenario).toMatch(/type: flush_only/);
  expect(scenario).toMatch(/percussion_pressure_bar: 100/);
  expect(scenario).toMatch(/type: abort/);

  // Run again by the command line, the saved scenario gives the same tables.
  const saved = path.join(WORKSPACE, "runs", runId);
  const again = fs.mkdtempSync(path.join(os.tmpdir(), "mwd-again-"));
  try {
    execFileSync("mwd-sim", ["run", path.join(saved, "scenario.yaml"), "--out", again], { stdio: "pipe" });
    const first = csvFiles(saved);
    const second = csvFiles(again);
    expect([...second.keys()].sort()).toEqual([...first.keys()].sort());
    expect(first.size).toBeGreaterThan(5);
    for (const [name, bytes] of first) expect(second.get(name)!.equals(bytes), name).toBe(true);
  } finally {
    fs.rmSync(again, { recursive: true, force: true });
  }
  await page.request.delete(`/api/runs/${runId}`);
});

test("a control mode with its target, a command that is not taken, and coming back to a session", async ({ page }) => {
  const preset = await (await page.request.get("/api/presets/small_time")).json();
  const yaml = (preset.yaml as string).replace("cols: 1", "cols: 2");
  const made = await page.request.post("/api/sessions", { data: { yaml, truth: false } });
  const { session_id: id } = await made.json();
  await page.goto(`/drill/${id}`);

  // Opened by its address, the session waits.
  await expect(drill(page)).toHaveAttribute("data-running", "false");
  await expect(page.getByTestId("drill-hole")).toHaveText("공 1/2 (H001)");
  await expect(page.getByTestId("drill-clock")).toHaveText("0:00");
  await expect(page.getByTestId("drill-state")).toHaveText("멈춤");

  // A mode that needs a target is applied with it.
  await page.getByTestId("mode").selectOption("const_rop");
  await expect(page.getByTestId("mode-apply")).toBeDisabled();
  await page.getByTestId("mode-target").fill("0.6");
  await page.getByTestId("mode-apply").click();
  await page.getByTestId("drill-start").click();
  await expect(page.getByTestId("mode-now")).toHaveAttribute("data-mode", "const_rop");

  // A command that the state does not take is said to be dropped, with the state.
  await page.getByTestId("cmd-reenter").click();
  await expect(page.getByTestId("command-last")).toHaveAttribute("data-type", "reenter");
  await expect(page.getByTestId("command-last")).toHaveAttribute("data-taken", "0");
  await expect(page.getByTestId("command-last")).toContainText("재진입 · 받지 않음 (지금 상태:");
  await expect(page.getByTestId("command-count")).toContainText("받지 않은 명령 1개");

  await page.getByTestId("auto-next").uncheck();
  await page.getByTestId("drill-speed-max").click();
  await expect(page.getByTestId("hole-over")).toContainText("H001 끝 · 계획 깊이 도달", { timeout: 30_000 });
  // (Not at the highest speed: the last hole must not be over before the pause.)
  await page.getByTestId("drill-speed-20").click();
  await page.getByTestId("drill-next").click();
  await expect(page.getByTestId("drill-hole")).toHaveText("공 2/2 (H002)");
  const rows = async () => Number(await page.getByTestId("live-log").getAttribute("data-rows"));
  await expect.poll(rows).toBeGreaterThan(2);
  await page.getByTestId("drill-pause").click();
  await expect(drill(page)).toHaveAttribute("data-running", "false");
  await expect(drill(page)).toHaveAttribute("data-hole-open", "true");

  // The screen comes back to the same session after a reload; the hole waits meanwhile.
  await page.reload();
  await expect(page.getByTestId("drill-hole")).toHaveText("공 2/2 (H002)");
  await expect(drill(page)).toHaveAttribute("data-running", "false");
  expect(await rows()).toBeGreaterThan(2);
  await expect(page.getByTestId("map-H001")).toHaveAttribute("data-state", "done");

  // The address of the old manual screen leads to the first screen.
  await page.goto("/manual");
  await expect(page.getByTestId("site-cards")).toBeVisible();
  await page.goBack();

  await page.getByTestId("drill-end").click();
  await expect(page).toHaveURL(/\/review\/small_time-/);
  await expect(page.getByTestId("review")).toHaveAttribute("data-kind", "manual");
  const runId = decodeURIComponent(new URL(page.url()).pathname.split("/").pop()!);
  await page.goto("/runs");
  await expect(page.locator("tr", { hasText: runId }).locator(".badge-manual")).toBeVisible();
  await page.request.delete(`/api/runs/${runId}`);
});
