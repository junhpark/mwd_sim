import type { Page } from "@playwright/test";

import { expect, shot, test } from "./helpers";

const tracks = (page: Page) => page.getByTestId("tracks");
const keys = async (page: Page) => (await tracks(page).getAttribute("data-tracks"))!.split(",");

/** Share of the pixels of the track canvas that are not the white surface. */
async function inked(page: Page): Promise<number> {
  return page.evaluate(() => {
    const canvas = document.querySelector<HTMLCanvasElement>('[data-testid="tracks"] canvas')!;
    const data = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height).data;
    let drawn = 0;
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3]! > 0 && (data[i]! < 250 || data[i + 1]! < 250 || data[i + 2]! < 250)) drawn++;
    }
    return drawn / (data.length / 4);
  });
}

/** Colours (as r,g,b) that occur on the track canvas at least `min` times. */
async function colors(page: Page, min = 30): Promise<Set<string>> {
  const found = await page.evaluate((least) => {
    const canvas = document.querySelector<HTMLCanvasElement>('[data-testid="tracks"] canvas')!;
    const data = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height).data;
    const counts = new Map<string, number>();
    for (let i = 0; i < data.length; i += 4) {
      const key = `${data[i]},${data[i + 1]},${data[i + 2]}`;
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return [...counts].filter(([, n]) => n >= least).map(([key]) => key);
  }, min);
  return new Set(found);
}

/** Move the mouse to a position of the main axis (m or s) over the tracks. */
async function pointAt(page: Page, position: number, across = 0.5): Promise<[number, number]> {
  const box = (await tracks(page).boundingBox())!;
  const axis = await tracks(page).getAttribute("data-axis");
  const [v0, v1] = (await tracks(page).getAttribute("data-view"))!.split(",").map(Number);
  const share = (position - v0!) / (v1! - v0!);
  const [s0, s1] = (await tracks(page).getAttribute("data-span"))!.split(",").map(Number);
  const [p0, p1] = (await tracks(page).getAttribute("data-plots"))!.split(",").map(Number);
  const along = s0! + (s1! - s0!) * share;
  const cross = p0! + (p1! - p0!) * across;
  // The mouse is on whole pixels, and the browser cuts a fraction off: the next pixel
  // is the first one at or past the position (a pixel is some 0.02 m of a 15 m hole).
  const point: [number, number] =
    axis === "depth"
      ? [box.x + cross, Math.ceil(box.y + along)]
      : [Math.ceil(box.x + along), box.y + cross];
  await page.mouse.move(point[0], point[1]);
  return point;
}

const BLUE = "37,125,224"; // measured
const SOFT = "37,125,224"; // first rock unit shares the first categorical slot
const ORANGE = "244,114,48"; // second rock unit / trusted bottom
const STATE_OTHER = "231,231,231";

test("the tracks of a time-domain hole are drawn on the depth and the time axis", async ({ page }) => {
  await page.goto("/runs/bench_rotary_time");
  await expect(tracks(page)).toHaveAttribute("data-axis", "depth");
  await expect(tracks(page)).toHaveAttribute("data-rows", "300");
  await expect.poll(() => keys(page)).toEqual([
    "lithology",
    "rop_m_s",
    "p_feed_A",
    "p_rot_in",
    "rpm",
    "air_p",
    "wob_N",
    "torque_bit_Nm",
    "state",
    "events",
    "quality",
  ]);
  await expect.poll(() => inked(page)).toBeGreaterThan(0.08); // once the tracks are drawn
  const drawn = await colors(page);
  expect(drawn.has(BLUE)).toBe(true);
  expect(drawn.has(ORANGE)).toBe(true); // the second rock unit of the truth column
  await pointAt(page, 7.42);
  await expect(page.getByTestId("cursor-readout")).toContainText(/십자선 7\.4\d* m/);
  await expect(page.getByTestId("cursor-readout")).toContainText("상태 DRILL");
  await expect(page.getByTestId("cursor-readout")).toContainText("암종(실제) medium");
  await shot(page, "viewer_depth");

  // On the time axis the state band shows the pipe change of this hole.
  await page.getByTestId("axis-time").click();
  await expect(tracks(page)).toHaveAttribute("data-axis", "time");
  await expect(tracks(page)).toHaveAttribute("data-rows", /^1\d{4}$/);
  await expect.poll(() => keys(page)).toEqual(
    expect.arrayContaining(["events", "state", "depth", "p_feed_A", "rpm", "rop_m_s"]),
  );
  expect((await colors(page)).has(STATE_OTHER)).toBe(true);
  await pointAt(page, 780, 0.02);
  await expect(page.getByTestId("cursor-readout")).toContainText("ROD_CHANGE");
  await expect(page.getByTestId("legend")).toContainText("명령");
  await shot(page, "viewer_time");
});

test("with the truth switch off, no truth is drawn and none is asked for", async ({ page }) => {
  await page.goto("/runs/bench_rotary_time");
  await expect(tracks(page)).toHaveAttribute("data-rows", "300");
  await expect.poll(() => keys(page)).toContain("lithology");
  const withTruth = await colors(page);
  expect(withTruth.has(ORANGE)).toBe(true);
  await expect(tracks(page)).toHaveAttribute("data-series", /rop_true_m_s:truth/);

  await page.getByTestId("truth-switch").uncheck();
  await expect(tracks(page)).not.toHaveAttribute("data-tracks", /lithology/);
  const asked: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/")) asked.push(request.url());
  });
  await page.getByTestId("hole-select").selectOption("H002");
  await expect(page).toHaveURL(/hole=H002/);
  await expect(tracks(page)).toHaveAttribute("data-rows", "300");
  // Both holes have 300 rows: wait until the tracks of the new hole are drawn.
  await expect.poll(async () => (await colors(page)).has(BLUE)).toBe(true);
  const without = await colors(page);
  expect(without.has(ORANGE)).toBe(false); // no rock column
  await expect(tracks(page)).not.toHaveAttribute("data-series", /:truth/); // no truth curve
  expect(without.has(BLUE)).toBe(true);
  await expect(page.getByTestId("legend")).not.toContainText("실제");

  const [x, y] = await pointAt(page, 3.02);
  await page.mouse.click(x, y);
  await expect(page.getByTestId("detail-where")).toContainText("H002");
  await expect(page.getByTestId("detail-truth")).toHaveCount(0);
  await page.getByTestId("axis-time").click();
  await expect(tracks(page)).toHaveAttribute("data-axis", "time");
  await page.getByTestId("axis-depth").click();
  await expect(tracks(page)).toHaveAttribute("data-axis", "depth");

  expect(asked.length).toBeGreaterThanOrEqual(4);
  expect(asked.filter((url) => url.includes("truth"))).toEqual([]);
  await shot(page, "viewer_no_truth");
  expect(SOFT).toBe(BLUE);
});

test("picking an interval shows its values with their kind and the configuration", async ({ page }) => {
  await page.goto("/runs/bench_rotary_time?hole=H001");
  await expect(tracks(page)).toHaveAttribute("data-rows", "300");
  await expect(page.getByTestId("detail")).toContainText("구간을 누르면");
  const [x, y] = await pointAt(page, 2.02);
  await page.mouse.click(x, y);
  await expect(page.getByTestId("detail-where")).toHaveText("H001 · 2–2.05 m");
  const values = page.getByTestId("detail-values");
  await expect(values.locator('tr[data-channel="p_feed_A"]')).toContainText("센서");
  await expect(values.locator('tr[data-channel="p_feed_A"]')).toContainText("bar");
  await expect(values.locator('tr[data-channel="rop_m_s"]')).toContainText("환산");
  await expect(values.locator('tr[data-channel="rop_m_s"]')).toContainText("m/min");
  await expect(values.locator('tr[data-channel="p_perc"]')).toContainText("설치하지 않음");
  await expect(page.getByTestId("detail-setup")).toContainText("R1-A");
  await expect(page.getByTestId("detail-setup")).toContainText("R1-A-B01");
  await expect(page.getByTestId("detail-truth")).toContainText("unit_name");
  await shot(page, "viewer_detail");

  // An interval of the stretch at the feed speed limit carries quality bits.
  const [x2, y2] = await pointAt(page, 6.02);
  await page.mouse.click(x2, y2);
  await expect(page.getByTestId("detail-where")).toContainText("6–6.05 m");
  await expect(page.getByTestId("detail")).toContainText("LIMIT");
  await expect(page.getByTestId("detail-quality")).toContainText("control_intervention");
});

test("the wheel zooms, dragging pans, and playing moves the crosshair", async ({ page }) => {
  await page.goto("/runs/bench_rotary_time");
  await expect(tracks(page)).toHaveAttribute("data-view", "0,15");
  const [x, y] = await pointAt(page, 7.5);
  await page.mouse.wheel(0, -400);
  await expect(tracks(page)).not.toHaveAttribute("data-view", "0,15");
  const [a, b] = (await tracks(page).getAttribute("data-view"))!.split(",").map(Number);
  expect(b! - a!).toBeLessThan(15);
  expect(a!).toBeLessThan(7.5);
  expect(b!).toBeGreaterThan(7.5);
  await page.mouse.down();
  await page.mouse.move(x, y + 60, { steps: 4 });
  await page.mouse.up();
  const [c] = (await tracks(page).getAttribute("data-view"))!.split(",").map(Number);
  expect(c!).toBeLessThan(a!); // dragged down: earlier depths come into view
  await page.getByRole("button", { name: "전체 보기" }).click();
  await expect(tracks(page)).toHaveAttribute("data-view", "0,15");

  const readout = page.getByTestId("cursor-readout");
  await pointAt(page, 1.0);
  await expect(readout).toContainText(/십자선 (0\.9[5-9]\d*|1(\.0\d*)?) m/);
  const before = await readout.textContent();
  await page.getByTestId("speed").selectOption("300");
  await page.getByTestId("play").click();
  await expect(readout).toHaveAttribute("data-playing", "1");
  await expect(readout).not.toHaveText(before!, { timeout: 15_000 });
  await page.getByTestId("play").click();
  await expect(readout).toHaveAttribute("data-playing", "0");
  const depth = Number((await readout.textContent())!.match(/십자선 ([\d.]+) m/)![1]);
  expect(depth).toBeGreaterThan(1.02);
});

test("an imported log without truth data opens, with the truth switch off", async ({ page }) => {
  const asked: string[] = [];
  page.on("request", (request) => asked.push(request.url()));
  await page.goto("/runs/imported");
  await expect(page.getByTestId("viewer-run-name")).toHaveText("example_import");
  await expect(page.getByTestId("truth-switch")).toBeDisabled();
  await expect(page.getByTestId("truth-switch")).not.toBeChecked();
  await expect(page.getByTestId("axis-time")).toBeDisabled();
  await expect(tracks(page)).toHaveAttribute("data-rows", "150");
  await expect.poll(() => keys(page)).toEqual(expect.arrayContaining(["rop_m_s", "p_feed_A", "rpm"]));
  await expect.poll(() => keys(page)).not.toContain("lithology");
  await expect.poll(() => inked(page)).toBeGreaterThan(0.03); // once the tracks are drawn
  // Said beside the switch and under the 3D view.
  await expect(page.getByText("이 기록에는 실제 암반 자료가 없습니다.")).toHaveCount(2);
  const [x, y] = await pointAt(page, 1.0);
  await page.mouse.click(x, y);
  await expect(page.getByTestId("detail-where")).toContainText("m");
  await expect(page.getByTestId("detail-truth")).toHaveCount(0);
  expect(asked.filter((url) => url.includes("truth"))).toEqual([]);
  await shot(page, "viewer_imported");
});

test("a quasi-static run has the depth axis only", async ({ page }) => {
  await page.goto("/runs/bench_rotary?hole=H050");
  await expect(page.getByTestId("hole-select")).toHaveValue("H050");
  await expect(page.getByTestId("axis-time")).toBeDisabled();
  await expect(tracks(page)).toHaveAttribute("data-axis", "depth");
  await expect.poll(() => inked(page)).toBeGreaterThan(0.05); // once the tracks are drawn
  await page.getByRole("button", { name: "next hole" }).click();
  await expect(page).toHaveURL(/hole=H051/);
});
