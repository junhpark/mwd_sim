// A display scale of 125% with scrollbars shown (project "scale" of
// playwright.config.ts). With these, a frame can end on a fraction of a pixel, and a
// layout that is rounded up overflows it: scrollbars come, the frame shrinks, the layout
// follows, the scrollbars go, and the frame flips between two sizes for good. The
// ordinary tests cannot see this: headless Chrome hides scrollbars and runs at scale 1.
//
// For a set of window sizes, every element of a screen is watched for 0.3 s
// after the window was resized and the layout had time to settle. No element may change
// its size twice or more by itself.

import { type Page } from "@playwright/test";

import { endDrill, expect, test } from "./helpers";

const WIDTHS = Array.from({ length: 18 }, (_, i) => 1990 + 7 * i); // 1990 ... 2109
const HEIGHTS = [1001, 1008, 1013];
/** All 54 sizes, for the screens with log tracks. */
export const ALL_SIZES = WIDTHS.flatMap((width) => HEIGHTS.map((height) => ({ width, height })));
/** Every width once, the heights in turn: 18 sizes. */
export const SOME_SIZES = WIDTHS.map((width, i) => ({ width, height: HEIGHTS[i % 3]! }));

/** Elements whose client size changed twice or more while the page was left alone for `ms`. */
async function restless(page: Page, ms: number): Promise<string[]> {
  return page.evaluate(async (duration) => {
    const elements = [...document.querySelectorAll<HTMLElement>("#root *")].filter(
      (element) => element.clientWidth > 0 || element.clientHeight > 0,
    );
    const last = elements.map((element) => [element.clientWidth, element.clientHeight]);
    const changes = new Map<number, number>();
    const end = performance.now() + duration;
    while (performance.now() < end) {
      await new Promise((resolve) => requestAnimationFrame(resolve));
      elements.forEach((element, i) => {
        const [w, h] = last[i]!;
        if (element.clientWidth !== w || element.clientHeight !== h) {
          changes.set(i, (changes.get(i) ?? 0) + 1);
          last[i] = [element.clientWidth, element.clientHeight];
        }
      });
    }
    // One change is a layout that settles late (data that arrives); a frame that flips
    // changes again and again.
    const flipping = [...changes].filter(([, count]) => count >= 2);
    return flipping.map(([i, count]) => {
      const element = elements[i]!;
      const name = element.dataset.testid ?? (element.className || element.tagName).toString();
      return `${name} changed its size ${count} times`;
    });
  }, ms);
}

/** The sizes at which some element of the screen does not keep its size. */
export async function unsteadySizes(
  page: Page,
  sizes: { width: number; height: number }[],
  watchMs = 300,
): Promise<string[]> {
  const found: string[] = [];
  for (const size of sizes) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200); // the layout follows the new size
    let changed = await restless(page, watchMs);
    // A slow machine can still be laying the new size out (the frame, then its
    // scrollbars: two changes). A frame that flips goes on flipping: it is watched again.
    if (changed.length) changed = await restless(page, watchMs);
    if (changed.length) found.push(`${size.width}x${size.height}: ${changed.slice(0, 3).join("; ")}`);
  }
  return found;
}

test.beforeEach(async ({ page }) => {
  // The project runs at scale 1.25 with scrollbars that take room.
  await page.goto("/");
  const seen = await page.evaluate(() => {
    const probe = document.createElement("div");
    probe.style.cssText = "width:100px;height:100px;overflow:scroll;position:absolute;top:-999px";
    document.body.append(probe);
    const bar = probe.offsetWidth - probe.clientWidth;
    probe.remove();
    return { scale: devicePixelRatio, bar };
  });
  expect(seen.scale).toBe(1.25);
  expect(seen.bar).toBeGreaterThan(0);
});

test("the viewer keeps its frames still: depth and time axis", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto("/runs/bench_rotary_time");
  await expect(page.getByTestId("tracks")).toHaveAttribute("data-rows", /^[1-9]/);
  expect(await unsteadySizes(page, ALL_SIZES)).toEqual([]);
  await page.getByTestId("axis-time").click();
  await expect(page.getByTestId("tracks")).toHaveAttribute("data-axis", "time");
  expect(await unsteadySizes(page, SOME_SIZES)).toEqual([]);
});

test("the run list keeps its frames still", async ({ page }) => {
  await page.goto("/runs");
  await expect(page.getByTestId("runs-table")).toBeVisible();
  expect(await unsteadySizes(page, SOME_SIZES)).toEqual([]);
});

test("the site screen keeps its sizes, with a card chosen and a help text open", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("site-cards").locator("button")).toHaveCount(4);
  await page.getByTestId("site-card-fan_longhole").click();
  await page.getByTestId("site-detail").getByRole("button", { name: "풀이" }).first().click();
  expect(await unsteadySizes(page, SOME_SIZES)).toEqual([]);
});

test("the drill screen keeps its sizes while a hole is drilled", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("site-card-drift_percussive").click();
  await page.getByTestId("site-start").click();
  await expect(page.getByTestId("drill")).toHaveAttribute("data-running", "true");
  expect(await unsteadySizes(page, SOME_SIZES)).toEqual([]);
  await endDrill(page);
});

test("the scenario screen keeps its frames still", async ({ page }) => {
  await page.goto("/scenario");
  await page.getByTestId("preset").selectOption("small_time");
  await expect(page.getByTestId("preview")).toBeVisible();
  await expect(page.getByTestId("status")).not.toContainText("검증 중");
  expect(await unsteadySizes(page, SOME_SIZES)).toEqual([]);
});

test("the comparison keeps its frames still", async ({ page }) => {
  await page.goto("/compare");
  await expect(page.getByTestId("compare-example")).toHaveValue("bench_modes");
  await expect(page.getByTestId("variant")).toHaveCount(2);
  expect(await unsteadySizes(page, SOME_SIZES)).toEqual([]);
});

test("the drill screen keeps its sizes while a session waits", async ({ page }) => {
  const preset = await (await page.request.get("/api/presets/small_time")).json();
  const made = await page.request.post("/api/sessions", { data: { yaml: preset.yaml, truth: false } });
  const { session_id: id } = await made.json();
  // An open session that has not been started: nothing moves by itself.
  await page.goto(`/drill/${id}`);
  await expect(page.getByTestId("drill")).toHaveAttribute("data-running", "false");
  await expect(page.getByTestId("gauges").locator("figure").first()).toBeVisible();
  expect(await unsteadySizes(page, SOME_SIZES)).toEqual([]);
  await endDrill(page);
});

test("the result screen and the replay keep their sizes, playing too", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/review/bench_rotary_time");
  await expect(page.getByTestId("rate-H002")).toHaveAttribute("data-drawn", "1");
  expect(await unsteadySizes(page, SOME_SIZES)).toEqual([]);
  await page.getByTestId("review-replay").click();
  await expect(page.getByTestId("replay")).toHaveAttribute("data-hole", "H001");
  await page.getByTestId("replay-play").click();
  await expect(page.getByTestId("replay")).toHaveAttribute("data-playing", "true");
  expect(await unsteadySizes(page, SOME_SIZES)).toEqual([]);
  await page.goto("/replay/imported_time");
  await expect(page.getByTestId("hole-only")).toBeVisible();
  await page.getByTestId("replay-play").click();
  expect(await unsteadySizes(page, SOME_SIZES)).toEqual([]);
});
