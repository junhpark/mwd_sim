import type { Page } from "@playwright/test";

import { expect, INNER_WORDS, shot, test } from "./helpers";

const scene = (page: Page) => page.getByTestId("scene");
const replay = (page: Page) => page.getByTestId("replay");

type Columns = Record<string, (number | string | null)[]>;
interface GaugeInfo {
  channel: string;
  factor: number;
  offset: number;
  max: number;
}

/** The row of a sample table that was the last one at a time. */
function rowAt(columns: Columns, time_s: number): Record<string, number | string | null> {
  const times = columns.t_s as number[];
  let index = 0;
  for (let i = 0; i < times.length && times[i]! <= time_s; i++) index = i;
  return Object.fromEntries(Object.entries(columns).map(([name, column]) => [name, column[index] ?? null]));
}

/** The gauges show the values of a row, in their display units. */
async function expectGauges(page: Page, gauges: GaugeInfo[], row: Record<string, number | string | null>): Promise<void> {
  expect(gauges.length).toBeGreaterThan(3);
  for (const gauge of gauges) {
    const stored = row[gauge.channel] as number | null;
    const shown = page.getByTestId(`gauge-${gauge.channel}`);
    if (stored == null) {
      await expect(shown).toHaveAttribute("data-value", "");
      continue;
    }
    const value = stored * gauge.factor + gauge.offset;
    await expect.poll(async () => Math.abs(Number(await shown.getAttribute("data-value")) - value)).toBeLessThan(0.006 + Math.abs(value) * 1e-9 + (gauge.max >= 10 ? 0.05 : 0));
  }
}

test("the result screen shows the figures of the KPI response and leads on", async ({ page }) => {
  const kpi = await (await page.request.get("/api/runs/bench_rotary_time/kpi")).json();
  await page.goto("/review/bench_rotary_time");
  await expect(page.getByTestId("review")).toHaveAttribute("data-kind", "simulated");
  await expect(page.getByTestId("review-name")).toContainText("bench_rotary_time");
  await expect(page.getByTestId("review-name")).toContainText("공 2개");

  // Every large number is the value of the response.
  const keys = ["new_length_m", "total_time_h", "productivity_drilling_m_per_h", "n_rod_change", "n_limit", "n_anti_jam"];
  for (const key of keys) {
    const value = kpi.run[key] as number;
    expect(value, key).not.toBeNull();
    await expect(page.getByTestId(`kpi-${key}`)).toHaveAttribute("data-value", String(value));
  }
  await expect(page.getByTestId("kpi-new_length_m")).toContainText(`${(kpi.run.new_length_m as number).toFixed(2)}m`);
  await expect(page.getByTestId("kpi-productivity_drilling_m_per_h")).toContainText((kpi.run.productivity_drilling_m_per_h as number).toFixed(1));
  await expect(page.getByTestId("kpi-n_rod_change")).toContainText(`${kpi.run.n_rod_change}회`);
  const seconds = Math.round((kpi.run.total_time_h as number) * 3600);
  const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  await expect(page.getByTestId("kpi-total_time_h")).toContainText(clock);

  // A small plot of the penetration rate for every hole.
  for (const hole of ["H001", "H002"]) {
    await expect(page.getByTestId(`rate-${hole}`)).toHaveAttribute("data-drawn", "1");
    const length = kpi.holes.find((row: { hole_id: string }) => row.hole_id === hole).new_length_m as number;
    await expect(page.getByTestId(`rate-${hole}`)).toContainText(`${length.toFixed(2)} m`);
  }
  await page.getByTestId("rate-H001").locator("svg").hover();
  await expect(page.getByTestId("rate-H001").locator(".rate-read")).toContainText("m/min");
  const words = await page.getByTestId("review").innerText();
  expect(INNER_WORDS.filter((word) => words.includes(word))).toEqual([]);
  await shot(page, "review");

  // The ways on: download, analysis, replay, a new site.
  await expect(page.getByTestId("review-download")).toHaveAttribute("href", /\/api\/runs\/bench_rotary_time\/download$/);
  await page.getByTestId("review-analyse").click();
  await expect(page).toHaveURL(/\/runs\/bench_rotary_time$/);
  await page.goBack();
  await page.getByTestId("review-replay").click();
  await expect(page).toHaveURL(/\/replay\/bench_rotary_time$/);
  await expect(replay(page)).toHaveAttribute("data-hole", "H001");
  await page.getByTestId("replay-review").click();
  await expect(page).toHaveURL(/\/review\/bench_rotary_time$/);
  await page.getByTestId("review-new").click();
  await expect(page.getByTestId("site-cards")).toBeVisible();
});

test("a record without a time log has a result but no replay; many holes show the first plots", async ({ page, problems }) => {
  await page.goto("/review/bench_rotary");
  await expect(page.getByTestId("kpi-new_length_m")).toContainText("1440.00");
  await expect(page.getByTestId("review-replay")).toHaveAttribute("aria-disabled", "true");
  await expect(page.locator(".rate-plot")).toHaveCount(12);
  await expect(page.getByTestId("review-more")).toContainText("모두 96개");
  await page.goto("/replay/bench_rotary");
  await expect(page.getByTestId("replay-no-time-log")).toBeVisible();
  // A log that was brought in has blanks where it knows nothing.
  await page.goto("/review/imported");
  await expect(page.getByTestId("review")).toHaveAttribute("data-kind", "imported");
  await expect(page.getByTestId("kpi-n_limit")).toHaveAttribute("data-value", "");
  await expect(page.getByTestId("kpi-n_limit")).toContainText("–");
  await page.goto("/review/no-such-run");
  await expect(page.getByTestId("review-missing")).toBeVisible();
  // The 404 of the API shows up as a console error of the browser; it is expected here.
  problems.length = 0;
});

test("replay: at a chosen time the gauges, the rig and the log are those of the record", async ({ page }) => {
  test.setTimeout(120_000);
  const requests: string[] = [];
  page.on("request", (request) => requests.push(request.url()));
  const truthRequests = () => requests.filter((url) => /truth=|\/geology|\/truth/.test(url));
  const sample = (await (await page.request.get("/api/runs/bench_rotary_time/holes/H001/sample")).json()).columns as Columns;
  const { gauges } = (await (await page.request.get("/api/runs/bench_rotary_time/site")).json()) as { gauges: GaugeInfo[] };

  await page.goto("/replay/bench_rotary_time");
  await expect(replay(page)).toHaveAttribute("data-site", "bench");
  await expect(replay(page)).toHaveAttribute("data-playing", "false");
  await expect(scene(page)).toHaveAttribute("data-rig", "surface");

  // A moment of drilling.
  await page.getByTestId("replay-time").fill("400");
  const drilling = rowAt(sample, 400);
  expect(drilling.state).toBe("DRILL");
  await expect(replay(page)).toHaveAttribute("data-time", String(drilling.t_s));
  await expect(replay(page)).toHaveAttribute("data-state", "DRILL");
  await expect(page.getByTestId("replay-state")).toHaveText("천공 중");
  await expect(page.getByTestId("replay-depth")).toHaveText((drilling.bottom_m as number).toFixed(2));
  await expect(page.getByTestId("replay-clock")).toHaveText("6:40");
  await expectGauges(page, gauges, drilling);
  await expect(scene(page)).toHaveAttribute("data-state", "DRILL");
  await expect.poll(async () => Math.abs(Number(await scene(page).getAttribute("data-bit")) - (drilling.md_m as number))).toBeLessThan(0.01);
  await expect(scene(page)).toHaveAttribute("data-rods", String(drilling.rod_count));
  // The log holds the rows that were closed by then, and the events that had begun.
  const rows = Number(await page.getByTestId("live-log").getAttribute("data-rows"));
  expect(Math.abs(rows * 0.05 - (drilling.bottom_m as number))).toBeLessThan(0.11);
  await expect(page.getByTestId("events").locator('[data-type="limit"]')).toHaveCount(1);
  await expect(page.getByTestId("events").locator('[data-type="rod_change"]')).toHaveCount(0);

  // A moment of a rod change: the picture and the lamp follow the record.
  await page.getByTestId("replay-time").fill("800");
  const changing = rowAt(sample, 800);
  expect(changing.state).toBe("ROD_CHANGE");
  await expect(replay(page)).toHaveAttribute("data-state", "ROD_CHANGE");
  await expect(page.getByTestId("replay-state")).toHaveText("로드 교체");
  await expect(scene(page)).toHaveAttribute("data-state", "ROD_CHANGE");
  await expectGauges(page, gauges, changing);
  await expect(page.getByTestId("events").locator('[data-open="rod_change"]')).toHaveCount(1);
  await expect(page.getByTestId("recorded-mode")).toContainText("피드 일정");
  await expect(page.getByTestId("recorded")).toContainText("기록된 명령이 없습니다.");
  // No controls: nothing can be sent to a record.
  await expect(page.getByTestId("cmd-stop")).toHaveCount(0);
  await expect(page.getByTestId("set-rpm")).toHaveCount(0);
  await shot(page, "replay_rod_change");

  // Back in time: the log shrinks with it.
  await page.getByTestId("replay-time").fill("100");
  await expect.poll(async () => Number(await page.getByTestId("live-log").getAttribute("data-rows"))).toBeLessThan(rows);

  // Playing moves the time; the end of a hole leads to the next one.
  await page.getByTestId("replay-speed-300").click();
  await page.getByTestId("replay-play").click();
  await expect(replay(page)).toHaveAttribute("data-playing", "true");
  await expect.poll(async () => Number(await replay(page).getAttribute("data-time"))).toBeGreaterThan(400);
  await page.getByTestId("replay-pause").click();
  const paused = await replay(page).getAttribute("data-time");
  await page.waitForTimeout(400);
  await expect(replay(page)).toHaveAttribute("data-time", paused!);
  await page.getByTestId("replay-time").fill("1735");
  await page.getByTestId("replay-play").click();
  await expect(replay(page)).toHaveAttribute("data-hole", "H002", { timeout: 15_000 });
  await expect(page).toHaveURL(/hole=H002/);
  await page.getByTestId("replay-pause").click();
  await expect(page.getByTestId("map-H001")).toHaveAttribute("data-state", "done");
  await expect(page.getByTestId("map-H002")).toHaveAttribute("data-state", "current");

  // The rock of the record is asked for only once rock view is switched on.
  expect(truthRequests()).toEqual([]);
  await expect(scene(page)).toHaveAttribute("data-rock", "hidden");
  await page.getByTestId("replay-hole").selectOption("H001");
  await page.getByTestId("replay-time").fill("800");
  await page.getByTestId("rock-drilled").click();
  await expect(scene(page)).toHaveAttribute("data-rock", "drilled");
  await expect(scene(page)).toHaveAttribute("data-rock-drawn", "true");
  await expect(page.getByTestId("live-log")).toHaveAttribute("data-tracks", /^lithology,/);
  await expect(page.getByTestId("rock-legend")).toContainText("soft");
  expect(truthRequests().length).toBeGreaterThan(0);
  await shot(page, "replay_rock");
  await page.getByTestId("rock-hidden").click();
  await expect(scene(page)).toHaveAttribute("data-rock", "hidden");
  await expect(page.getByTestId("live-log")).not.toHaveAttribute("data-tracks", /lithology/);
  await expect(page.getByTestId("rock-legend")).toHaveCount(0);
});

test("a time log that was brought in opens in replay, without a rig and without truth", async ({ page }) => {
  const requests: string[] = [];
  page.on("request", (request) => requests.push(request.url()));
  const sample = (await (await page.request.get("/api/runs/imported_time/holes/H001/sample")).json()).columns as Columns;
  const { gauges, site } = (await (await page.request.get("/api/runs/imported_time/site")).json()) as { gauges: GaugeInfo[]; site: unknown };
  expect(site).toBeNull();

  await page.goto("/review/imported_time");
  await page.getByTestId("review-replay").click();
  await expect(replay(page)).toHaveAttribute("data-site", "");
  await expect(page.getByTestId("hole-only")).toContainText("현장 설정이 없어");
  await expect(scene(page)).toHaveCount(0);
  await expect(page.getByTestId("rock-hidden")).toHaveCount(0);

  await page.getByTestId("replay-time").fill("90");
  const row = rowAt(sample, 90);
  await expect(replay(page)).toHaveAttribute("data-time", String(row.t_s));
  await expect(replay(page)).toHaveAttribute("data-state", String(row.state));
  await expect(page.getByTestId("hole-only")).toHaveAttribute("data-bit", (row.bottom_m as number).toFixed(3));
  await expect(page.getByTestId("replay-depth")).toHaveText((row.bottom_m as number).toFixed(2));
  await expectGauges(page, gauges, row);
  await expect(page.getByTestId("live-log")).toHaveAttribute("data-rows", /^[1-9]/);
  await expect(page.getByTestId("recorded-mode")).toContainText("제어 방식의 기록이 없습니다.");
  await shot(page, "replay_imported");

  await page.getByTestId("replay-speed-60").click();
  await page.getByTestId("replay-play").click();
  // The record ends: the replay stops there.
  await expect(replay(page)).toHaveAttribute("data-playing", "false", { timeout: 20_000 });
  const times = sample.t_s as number[];
  await expect(replay(page)).toHaveAttribute("data-time", String(times[times.length - 1]));
  expect(requests.filter((url) => /truth=|\/geology/.test(url))).toEqual([]);
});

test("the viewer leads to the replay of the hole that it shows", async ({ page }) => {
  await page.goto("/runs/drift_percussive_time?hole=H003");
  await expect(page.getByTestId("to-replay")).toHaveText("운전석 화면으로 다시 보기");
  await page.getByTestId("to-replay").click();
  await expect(page).toHaveURL(/\/replay\/drift_percussive_time\?hole=H003$/);
  await expect(replay(page)).toHaveAttribute("data-hole", "H003");
  await expect(scene(page)).toHaveAttribute("data-rig", "jumbo");
  // A record without a time log has no replay.
  await page.goto("/runs/bench_rotary");
  await expect(page.getByTestId("to-replay")).toHaveAttribute("aria-disabled", "true");
});
