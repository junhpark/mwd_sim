import type { Page } from "@playwright/test";

import { endDrill, expect, pixelsNear, shot, shotColors, test } from "./helpers";

const scene = (page: Page) => page.getByTestId("scene");
// Names that only truth data carries.
const TRUTH_WORDS = ["unit_id", "is_void", "bottom_true", "truth_event", "unit_boundary", "ucs_"];

type RGB = [number, number, number];
const rgb = (hex: string): RGB => [1, 3, 5].map((at) => Number.parseInt(hex.slice(at, at + 2), 16)) as RGB;

/** Pixels of the 3D picture in one of the colours of the rock units. */
async function rockPixels(page: Page, colors: RGB[]): Promise<number> {
  const seen = await shotColors(page, scene(page).locator("canvas"), 1);
  return colors.reduce((sum, color) => sum + pixelsNear(seen, color, 6), 0);
}

test("the rock is hidden until rock view is on; drilled shows it down to the bit; hiding drops it", async ({ page }) => {
  test.setTimeout(120_000);
  const meta = await (await page.request.get("/api/meta")).json();
  const units: RGB[] = (meta.tracks.colors.categorical as string[]).slice(0, 3).map(rgb);

  // Everything that the server sends and everything that the screen asks for.
  const frames: string[] = [];
  const requests: string[] = [];
  page.on("websocket", (socket) => socket.on("framereceived", (frame) => frames.push(String(frame.payload))));
  page.on("request", (request) => requests.push(new URL(request.url()).pathname));
  const truthFrames = () => frames.filter((frame) => TRUTH_WORDS.some((word) => frame.includes(word)));
  const rockRequests = () => requests.filter((path) => path.includes("/geology"));

  await page.goto("/");
  await page.getByTestId("site-card-bench_rotary").click();
  await expect(page.getByTestId("site-rock-hidden")).toHaveAttribute("aria-checked", "true");
  await page.getByTestId("site-start").click();
  await page.getByTestId("drill-speed-60").click();
  await expect.poll(async () => Number(await scene(page).getAttribute("data-bit")), { timeout: 60_000 }).toBeGreaterThan(2);
  await page.getByTestId("drill-speed-1").click();

  // Hidden: the cut is one grey, the log has no rock band, and no truth has come or been asked for.
  await expect(page.getByTestId("rock-hidden")).toHaveAttribute("aria-checked", "true");
  await expect(scene(page)).toHaveAttribute("data-rock", "hidden");
  await expect(scene(page)).toHaveAttribute("data-rock-drawn", "false");
  await expect(page.getByTestId("live-log")).toHaveAttribute("data-rock", "0");
  await expect(page.getByTestId("live-log")).not.toHaveAttribute("data-tracks", /lithology/);
  await expect(page.getByTestId("rock-legend")).toHaveCount(0);
  await expect(page.getByTestId("true-bottom")).toHaveCount(0);
  expect(await rockPixels(page, units)).toBe(0);
  expect(frames.length).toBeGreaterThan(20);
  const hello = JSON.parse(frames.find((frame) => frame.includes('"type":"hello"') || frame.includes('"type": "hello"'))!);
  expect(hello.truth).toBe(false);
  expect(hello.hole.truth).toBeUndefined();
  expect(hello.status.truth).toBeUndefined();
  expect(truthFrames()).toEqual([]);
  expect(rockRequests()).toEqual([]);
  expect(requests.filter((path) => path.includes("truth"))).toEqual([]);

  // Drilled: the rock shows as far as the bit has gone and is grey below.
  const rows = Number(await page.getByTestId("live-log").getAttribute("data-rows"));
  await page.getByTestId("rock-drilled").click();
  await expect(page.getByTestId("rock-drilled")).toHaveAttribute("aria-checked", "true");
  await expect(scene(page)).toHaveAttribute("data-rock", "drilled");
  await expect(scene(page)).toHaveAttribute("data-rock-drawn", "true");
  await expect(page.getByTestId("live-log")).toHaveAttribute("data-rock", "1");
  await expect(page.getByTestId("live-log")).toHaveAttribute("data-tracks", /^lithology,/);
  expect(Number(await page.getByTestId("live-log").getAttribute("data-rows"))).toBeGreaterThanOrEqual(rows); // the log stays
  await expect(page.getByTestId("rock-legend")).toContainText("암반(실제)");
  await expect(page.getByTestId("true-bottom")).toContainText("실제 공저");
  expect(rockRequests().length).toBeGreaterThan(0);
  expect(truthFrames().length).toBeGreaterThan(0);
  await page.getByTestId("drill-pause").click();
  await expect.poll(() => rockPixels(page, units)).toBeGreaterThan(500);
  const drilled = await rockPixels(page, units);
  await shot(page, "rock_drilled");

  // All: the whole cut is in the colours of the rock.
  await page.getByTestId("rock-all").click();
  await expect(scene(page)).toHaveAttribute("data-rock", "all");
  await expect.poll(() => rockPixels(page, units)).toBeGreaterThan(drilled * 3);
  await shot(page, "rock_all");
  await page.getByTestId("rock-drilled").click();
  await expect.poll(() => rockPixels(page, units)).toBeLessThan(drilled * 1.2);

  // Hidden again: the band and the colours go, and nothing of the rock comes any more.
  await page.getByTestId("rock-hidden").click();
  await expect(scene(page)).toHaveAttribute("data-rock", "hidden");
  await expect(page.getByTestId("live-log")).toHaveAttribute("data-rock", "0");
  await expect(page.getByTestId("live-log")).not.toHaveAttribute("data-tracks", /lithology/);
  await expect(page.getByTestId("rock-legend")).toHaveCount(0);
  await expect(page.getByTestId("true-bottom")).toHaveCount(0);
  await expect.poll(() => rockPixels(page, units)).toBe(0);
  const before = truthFrames().length;
  const asked = rockRequests().length;
  await page.getByTestId("drill-start").click();
  await expect.poll(async () => Number(await scene(page).getAttribute("data-bit"))).toBeGreaterThan(2.1);
  expect(truthFrames().length).toBe(before);
  expect(rockRequests().length).toBe(asked);
  // The server refuses the rock of a session whose rock view is off.
  const id = new URL(page.url()).pathname.split("/").pop();
  expect((await page.request.get(`/api/sessions/${id}/geology`)).status()).toBe(403);
  await endDrill(page);
});

test("a session opened with the rock shown starts in the drilled view", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("site-card-fan_longhole").click();
  await page.getByTestId("site-rock-shown").click();
  await page.getByTestId("site-start").click();
  await expect(page.getByTestId("rock-drilled")).toHaveAttribute("aria-checked", "true");
  await expect(scene(page)).toHaveAttribute("data-rock", "drilled");
  await expect(scene(page)).toHaveAttribute("data-rock-drawn", "true");
  await page.getByTestId("drill-speed-60").click();
  await expect(page.getByTestId("live-log")).toHaveAttribute("data-tracks", /^lithology,/, { timeout: 30_000 });
  await expect.poll(async () => Number(await scene(page).getAttribute("data-bit")), { timeout: 60_000 }).toBeGreaterThan(1.2);
  await page.getByTestId("drill-pause").click();
  await shot(page, "rock_fan_drilled");
  await endDrill(page);
});
