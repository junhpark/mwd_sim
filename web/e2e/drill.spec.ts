import type { Page } from "@playwright/test";

import { endDrill, expect, pixelsNear, shot, shotColors, test } from "./helpers";

const BACKGROUND: [number, number, number] = [18, 21, 26]; // --c-bg
const MEASURED: [number, number, number] = [108, 178, 255]; // --c-measured

// The head of the longhole rig travels the length of a rod.
const SAMPLE_STROKE_M = 1.8;

const scene = (page: Page) => page.getByTestId("scene");
const number = async (page: Page, name: string) => Number(await scene(page).getAttribute(name));

async function open(page: Page, site: string): Promise<void> {
  await page.goto("/");
  await page.getByTestId(`site-card-${site}`).click();
  await page.getByTestId("site-start").click();
  await expect(page).toHaveURL(/\/drill\/[0-9a-f]{12}$/);
  await expect(scene(page).locator("canvas")).toBeVisible();
}

/** Share of the 3D picture that is not background. */
async function drawn(page: Page): Promise<number> {
  const colors = await shotColors(page, scene(page).locator("canvas"), 1);
  let total = 0;
  for (const count of colors.values()) total += count;
  return 1 - pixelsNear(colors, BACKGROUND, 3) / total;
}

test("the rig drills: the head and the depth go on, a rod is added, the next hole follows", async ({ page }) => {
  test.setTimeout(120_000);
  await open(page, "fan_longhole");
  await expect(scene(page)).toHaveAttribute("data-site", "fan");
  await expect(scene(page)).toHaveAttribute("data-rig", "longhole");
  await expect(scene(page)).toHaveAttribute("data-hole", "H001");
  await expect(scene(page)).toHaveAttribute("data-camera", "section");
  await expect.poll(() => drawn(page)).toBeGreaterThan(0.12); // the site, the rig and the holes

  // After the start the head goes forward on the feed and the hole gets deeper.
  await expect(scene(page)).toHaveAttribute("data-state", "DRILL", { timeout: 30_000 });
  await expect(scene(page)).toHaveAttribute("data-rods", "1");
  await expect(scene(page)).toHaveAttribute("data-rotating", "true");
  await expect(scene(page)).toHaveAttribute("data-hammering", "true");
  const depth = async () => Number(await page.getByTestId("drill-depth").textContent());
  const travel = await number(page, "data-head-travel");
  const bit = await number(page, "data-bit");
  const deep = await depth();
  await expect.poll(() => number(page, "data-head-travel")).toBeGreaterThan(travel + 0.05);
  await expect.poll(() => number(page, "data-bit")).toBeGreaterThan(bit + 0.05);
  await expect.poll(depth).toBeGreaterThan(deep);
  // The picture and the number are the same depth (the picture is one message behind).
  expect(Math.abs((await number(page, "data-bit")) - (await depth()))).toBeLessThan(0.15);
  await expect(page.getByTestId("drill-rods")).toHaveText("로드 1개");
  await shot(page, "drill_fan");

  // The live log grows with the hole, on the four tracks of the gauges.
  const log = page.getByTestId("live-log");
  await expect.poll(async () => Number(await log.getAttribute("data-rows"))).toBeGreaterThan(3);
  await expect(log).toHaveAttribute("data-tracks", "rop_m_s,p_feed_A,p_rot_in,p_perc");
  expect(pixelsNear(await shotColors(page, log.locator("canvas").first(), 1), MEASURED, 12)).toBeGreaterThan(50);
  await expect(page.getByTestId("log-legend")).toHaveText("계측값");

  // At 1.8 m a rod is changed: the head runs back, a rod comes in, and then there are two.
  // (Fast up to the joint and slowly through it: the change is not to be over before it
  // has been looked at.)
  await page.getByTestId("drill-speed-20").click();
  await expect.poll(() => number(page, "data-bit"), { timeout: 30_000 }).toBeGreaterThan(1.3);
  await page.getByTestId("drill-speed-5").click();
  await expect(scene(page)).toHaveAttribute("data-state", "ROD_CHANGE", { timeout: 30_000 });
  await expect(scene(page)).toHaveAttribute("data-rods", "1");
  await expect(page.getByTestId("drill-state")).toHaveText("로드 교체");
  const full = SAMPLE_STROKE_M;
  await expect.poll(() => number(page, "data-head-travel")).toBeLessThan(full - 1.5);
  await expect(scene(page)).not.toHaveAttribute("data-adding", "");
  expect(await number(page, "data-bit")).toBeCloseTo(1.8, 1);
  await shot(page, "drill_fan_rod_change");
  await expect(scene(page)).toHaveAttribute("data-rods", "2", { timeout: 30_000 });
  await expect(scene(page)).toHaveAttribute("data-state", "DRILL");
  await expect(scene(page)).toHaveAttribute("data-adding", "");
  await expect(page.getByTestId("drill-rods")).toHaveText("로드 2개");
  expect(await number(page, "data-head-travel")).toBeLessThan(0.6); // a new rod starts at the rear

  // The cameras. (At the pace of the rig meanwhile: the hole must not end under them.)
  await page.getByTestId("drill-speed-1").click();
  await page.getByTestId("camera-seat").click();
  await expect(scene(page)).toHaveAttribute("data-camera", "seat");
  await expect.poll(() => drawn(page)).toBeGreaterThan(0.12);
  await shot(page, "drill_fan_seat");
  await page.getByTestId("camera-wide").click();
  await expect(scene(page)).toHaveAttribute("data-camera", "wide");
  await shot(page, "drill_fan_wide");
  await page.getByTestId("camera-section").click();
  await page.getByTestId("follow").check();
  await expect(scene(page)).toHaveAttribute("data-follow", "true");
  await expect.poll(() => drawn(page)).toBeGreaterThan(0.12);
  await shot(page, "drill_fan_follow");
  await page.getByTestId("follow").uncheck();

  // The hole is drilled to its end. (The next hole waits until the end has been looked
  // at: a slow machine can take longer for that than the three seconds of the note.)
  await page.getByTestId("auto-next").uncheck();
  await page.getByTestId("drill-speed-max").click();
  await expect(page.getByTestId("hole-over")).toContainText("H001 끝 · 계획 깊이 도달", { timeout: 60_000 });
  await page.getByTestId("drill-speed-1").click(); // the next hole is not to run away from the checks
  await expect(scene(page)).toHaveAttribute("data-state", "END");
  await expect(scene(page)).toHaveAttribute("data-rods", "1"); // the rods are out
  expect(await depth()).toBeCloseTo(6, 1);
  await expect(page.getByTestId("map-H001")).toHaveAttribute("data-state", "current");
  // With "the next hole by itself" on, the next one starts after a moment.
  await page.getByTestId("auto-next").check();
  await expect(page.getByTestId("hole-over")).toContainText("뒤 다음 공");
  await expect(page.getByTestId("drill-hole")).toHaveText("공 2/5 (H002)", { timeout: 15_000 });
  await expect(scene(page)).toHaveAttribute("data-hole", "H002");
  await expect(page.getByTestId("map-H001")).toHaveAttribute("data-state", "done");
  await expect(page.getByTestId("map-H002")).toHaveAttribute("data-state", "current");
  await expect(page.getByTestId("map-H003")).toHaveAttribute("data-state", "planned");
  await expect(page.getByTestId("drill")).toHaveAttribute("data-running", "true");
  await expect.poll(depth).toBeLessThan(3); // the depth of the new hole
  await endDrill(page);
});

test("a face is drilled hole after hole; the next hole can wait for the operator", async ({ page }) => {
  test.setTimeout(120_000);
  await open(page, "drift_percussive");
  await expect(scene(page)).toHaveAttribute("data-site", "drift");
  await expect(scene(page)).toHaveAttribute("data-rig", "jumbo");
  await expect(scene(page)).toHaveAttribute("data-state", "DRILL", { timeout: 30_000 });
  const travel = await number(page, "data-head-travel");
  await expect.poll(() => number(page, "data-head-travel")).toBeGreaterThan(travel + 0.03);
  await expect.poll(() => drawn(page)).toBeGreaterThan(0.12);
  await shot(page, "drill_drift");

  // Without "next hole by itself" the hole that is over waits.
  await page.getByTestId("auto-next").uncheck();
  await page.getByTestId("drill-speed-max").click();
  await expect(page.getByTestId("hole-over")).toContainText("H001 끝", { timeout: 60_000 });
  await expect(page.getByTestId("drill")).toHaveAttribute("data-hole-open", "false");
  await page.waitForTimeout(3_500);
  await expect(page.getByTestId("drill-hole")).toHaveText("공 1/6 (H001)");
  await expect(scene(page)).toHaveAttribute("data-rods", "1");
  await page.getByTestId("drill-next").click();
  await expect(page.getByTestId("drill-hole")).toHaveText("공 2/6 (H002)");
  await expect(page.getByTestId("hole-over")).toHaveCount(0);
  await expect(scene(page)).toHaveAttribute("data-hole", "H002");
  // The carrier does not move between the holes of the face.
  await expect(scene(page)).toHaveAttribute("data-moved", "0.00");
  await endDrill(page);
});

test("a bench: the mast stands at the hole and the pipe goes down", async ({ page }) => {
  await open(page, "bench_rotary");
  await expect(scene(page)).toHaveAttribute("data-site", "bench");
  await expect(scene(page)).toHaveAttribute("data-rig", "surface");
  await page.getByTestId("drill-speed-60").click();
  await expect(scene(page)).toHaveAttribute("data-state", /COLLAR|DRILL/, { timeout: 30_000 });
  await expect(scene(page)).toHaveAttribute("data-hammering", "false"); // a rotary rig
  await expect.poll(() => number(page, "data-bit")).toBeGreaterThan(0.3);
  await expect(page.getByTestId("live-log")).toHaveAttribute("data-tracks", /^rop_m_s,p_feed_A,p_rot_in,air_p$/, { timeout: 30_000 });
  await expect.poll(() => drawn(page)).toBeGreaterThan(0.12);
  await shot(page, "drill_bench");

  // The tracks of the log can be chosen.
  await page.getByTestId("track-pick").click();
  await page.getByTestId("track-menu").getByLabel("회전 입구압").uncheck();
  await expect(page.getByTestId("live-log")).not.toHaveAttribute("data-tracks", /p_rot_in/);
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("track-menu")).toHaveCount(0);
  await endDrill(page);
});
