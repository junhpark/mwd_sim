import type { Page } from "@playwright/test";

import { expect, pixelsNear, shot, shotColors, test } from "./helpers";

const scene = (page: Page) => page.getByTestId("scene");
const frame = (page: Page) => page.getByTestId("scene-frame");
const tracks = (page: Page) => page.getByTestId("tracks");

const SOFT: [number, number, number] = [37, 125, 224];
const MEDIUM: [number, number, number] = [244, 114, 48];
const HARD: [number, number, number] = [0, 184, 148];

/** Screen position of a hole in the 3D view (a hook of the scene for these tests). */
async function holePoint(page: Page, holeId: string, share = 0.5): Promise<[number, number]> {
  const handle = await page.waitForFunction(
    ([id, at]) => {
      const element = document.querySelector('[data-testid="scene-frame"]') as
        | (HTMLElement & { holePoint?: (id: string, share: number) => [number, number] | null })
        | null;
      return element?.holePoint?.(id as string, at as number) ?? null;
    },
    [holeId, share] as const,
  );
  return (await handle.jsonValue()) as [number, number];
}

/** The picture of the 3D view, once something has been drawn in it. */
async function drawn(page: Page, least = 8): Promise<Map<string, number>> {
  await expect
    .poll(async () => (await shotColors(page, frame(page).locator("canvas"))).size, { timeout: 20_000 })
    .toBeGreaterThan(least);
  return shotColors(page, frame(page).locator("canvas"));
}

test("the 3D view shows the rock sections, structures and hole paths", async ({ page }) => {
  await page.goto("/runs/bench_rotary_time");
  await expect(scene(page)).toHaveAttribute("data-rock", "1");
  await expect(scene(page)).toHaveAttribute("data-holes", "2");
  await expect(scene(page)).toHaveAttribute("data-selected", "H001");
  const colors = await drawn(page, 20);
  // The three rock units of the sections, in the colours of the rock column.
  expect(pixelsNear(colors, SOFT)).toBeGreaterThan(2000);
  expect(pixelsNear(colors, MEDIUM)).toBeGreaterThan(2000);
  expect(pixelsNear(colors, HARD)).toBeGreaterThan(2000);
  const legend = page.getByTestId("scene-legend");
  await expect(legend).toContainText("암반(실제) · 암종");
  await expect(legend).toContainText("soft");
  await expect(legend).toContainText("공동");
  await expect(legend).toContainText("신규 관입률");
  await expect(legend).toContainText("m/min");
  await shot(page, "scene_iso");

  // Another field and another direction.
  await page.getByTestId("rock-field").selectOption("ucs_MPa");
  await expect(scene(page)).toHaveAttribute("data-field", "ucs_MPa");
  await expect(legend).toContainText("일축압축강도");
  await expect(legend).toContainText("MPa");
  await page.getByTestId("view-south").click();
  await expect(scene(page)).toHaveAttribute("data-view", "south");
  await expect
    .poll(async () => pixelsNear(await shotColors(page, frame(page).locator("canvas")), MEDIUM))
    .toBeLessThan(200);
  await shot(page, "scene_south_ucs");

  // Moving a section changes the picture.
  await page.getByTestId("view-iso").click();
  const before = await shotColors(page, frame(page).locator("canvas"));
  await page.getByTestId("section-2").fill("40");
  await expect
    .poll(async () => {
      const after = await shotColors(page, frame(page).locator("canvas"));
      return [...after].some(([key, n]) => Math.abs((before.get(key) ?? 0) - n) > 300);
    })
    .toBe(true);
});

test("clicking a hole in the 3D view opens its tracks", async ({ page }) => {
  await page.goto("/runs/drift_percussive_time");
  await expect(scene(page)).toHaveAttribute("data-holes", "6");
  await expect(page.getByTestId("hole-select")).toHaveValue("H001");
  await drawn(page);
  const [x, y] = await holePoint(page, "H004", 0.7);
  await page.mouse.move(x, y);
  await expect(page.locator(".scene-tip")).toHaveText("H004");
  await page.mouse.click(x, y);
  await expect(page).toHaveURL(/hole=H004/);
  await expect(page.getByTestId("hole-select")).toHaveValue("H004");
  await expect(scene(page)).toHaveAttribute("data-selected", "H004");
  await expect(tracks(page)).toHaveAttribute("data-rows", "200");

  // Turning the view by dragging does not pick a hole.
  const [x2, y2] = await holePoint(page, "H002", 0.5);
  await page.mouse.move(x2, y2);
  await page.mouse.down();
  await page.mouse.move(x2 + 60, y2 + 20, { steps: 5 });
  await page.mouse.up();
  await expect(page.getByTestId("hole-select")).toHaveValue("H004");
  await shot(page, "scene_drift");
});

test("the bit marker follows the crosshair of the tracks", async ({ page }) => {
  await page.goto("/runs/bench_rotary_time");
  await expect(scene(page)).toHaveAttribute("data-holes", "2");
  await expect(scene(page)).toHaveAttribute("data-bit", "");
  const box = (await tracks(page).boundingBox())!;
  const [s0, s1] = (await tracks(page).getAttribute("data-span"))!.split(",").map(Number);
  await page.mouse.move(box.x + 200, box.y + s0! + (s1! - s0!) * 0.5); // 7.5 m of 15 m
  await expect(page.getByTestId("cursor-readout")).toContainText(/십자선 7\.[45]\d* m/);
  // The collar of H001 is at (7, 6, 16) and the hole is vertical.
  await expect(scene(page)).toHaveAttribute("data-bit", /^7\.000,6\.000,8\.[45]\d\d$/);
  await expect(page.getByTestId("scene-legend")).toContainText("비트 위치");
});

test("with the truth switch off the rock is gone and none is asked for", async ({ page }) => {
  await page.goto("/runs/bench_rotary_time");
  await expect(scene(page)).toHaveAttribute("data-rock", "1");
  await drawn(page, 20);
  const asked: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/")) asked.push(request.url());
  });
  await page.getByTestId("truth-switch").uncheck();
  await expect(scene(page)).toHaveAttribute("data-rock", "0");
  await expect(page.getByTestId("rock-note")).toHaveText("실제 암반 보기를 꺼서 암반과 구조를 숨겼습니다.");
  await expect(page.getByTestId("scene-legend")).not.toContainText("암반");
  await expect(page.getByTestId("scene-legend")).not.toContainText("구조");
  await expect(page.getByTestId("rock-field")).toHaveCount(0);
  await expect
    .poll(async () => {
      const colors = await shotColors(page, frame(page).locator("canvas"));
      return pixelsNear(colors, MEDIUM) + pixelsNear(colors, HARD);
    })
    .toBeLessThan(50);
  // The hole paths are measured data: they stay.
  await expect(scene(page)).toHaveAttribute("data-holes", "2");
  await page.getByTestId("path-channel").selectOption("rpm");
  await expect(page.getByTestId("scene-legend")).toContainText("rpm");
  await page.getByTestId("hole-select").selectOption("H002");
  await expect(scene(page)).toHaveAttribute("data-selected", "H002");
  expect(asked.length).toBeGreaterThanOrEqual(3);
  expect(asked.filter((url) => url.includes("truth") || url.includes("geology"))).toEqual([]);
  await shot(page, "scene_no_truth");
});

test("a run of 96 holes opens in the 3D view", async ({ page }) => {
  await page.goto("/runs/bench_rotary");
  await expect(scene(page)).toHaveAttribute("data-holes", "96");
  await expect(scene(page)).toHaveAttribute("data-rock", "1");
  const colors = await drawn(page, 30);
  expect(pixelsNear(colors, HARD)).toBeGreaterThan(2000);
  await expect(page.getByTestId("scene-legend")).toContainText("파쇄대");
  await page.getByTestId("view-top").click();
  await expect(scene(page)).toHaveAttribute("data-view", "top");
  const [x, y] = await holePoint(page, "H050", 0);
  await page.mouse.click(x, y);
  await expect(page.getByTestId("hole-select")).toHaveValue("H050");
  await expect(tracks(page)).toHaveAttribute("data-rows", "300");
  await shot(page, "scene_bench_top");
  await page.getByTestId("view-iso").click();
  await drawn(page, 30);
  await shot(page, "scene_bench");
});

test("a log without positions or rock still opens, and the 3D view can be closed", async ({ page }) => {
  await page.goto("/runs/imported");
  await expect(page.getByTestId("rock-note")).toHaveText("이 기록에는 실제 암반 자료가 없습니다.");
  await expect(scene(page)).toHaveAttribute("data-rock", "0");
  await expect(tracks(page)).toHaveAttribute("data-rows", "150");
  await page.getByTestId("scene-switch").uncheck();
  await expect(scene(page)).toHaveCount(0);
  await expect(tracks(page)).toHaveAttribute("data-rows", "150");
});
