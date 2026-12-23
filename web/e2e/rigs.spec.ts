import path from "node:path";

import type { Page } from "@playwright/test";

import { expect, pixelsNear, shotColors, test } from "./helpers";

const BACKGROUND: [number, number, number] = [18, 21, 26]; // --c-bg
const ACCENT: [number, number, number] = [240, 166, 58]; // the lamp when it is lit
const KINDS = [
  ["bench", "surface"],
  ["drift", "jumbo"],
  ["fan", "longhole"],
] as const;

const figure = (page: Page, site: string) => page.getByTestId(`rig-${site}`);

/** Share of the picture of a model that is not background. */
async function drawn(page: Page, site: string): Promise<number> {
  const colors = await shotColors(page, figure(page, site).locator("canvas"), 1);
  let total = 0;
  for (const count of colors.values()) total += count;
  return 1 - pixelsNear(colors, BACKGROUND, 3) / total;
}

async function lampPixels(page: Page, site: string): Promise<number> {
  return pixelsNear(await shotColors(page, figure(page, site).locator("canvas"), 1), ACCENT, 1);
}

test("the three rig models are drawn, each in the pose that it is given", async ({ page }) => {
  await page.goto("/rigs?md=1&state=DRILL");
  for (const [site, kind] of KINDS) {
    const model = figure(page, site);
    await expect(model).toHaveAttribute("data-kind", kind);
    await expect(model).toHaveAttribute("data-state", "DRILL");
    await expect(model).toHaveAttribute("data-rods", "1");
    await expect(model).toHaveAttribute("data-bit", "1.000");
    await expect.poll(() => drawn(page, site)).toBeGreaterThan(0.03);
    // One picture of each rig alone.
    await model.screenshot({ path: path.join("test-results", "shots", `rig_${kind}.png`) });
  }
  const travel = async (site: string) => Number(await figure(page, site).getAttribute("data-head-travel"));
  const shallow = await travel("fan");

  // Deeper in the same rod: the head is further along the feed.
  await page.goto("/rigs?md=1.6&state=DRILL");
  await expect(figure(page, "fan")).toHaveAttribute("data-bit", "1.600");
  expect((await travel("fan")) - shallow).toBeCloseTo(0.6, 3);

  // Past two connections of the 1.8 m rods: three rods, and the head is back at the start of a rod.
  await page.goto("/rigs?hole=2&md=4&state=DRILL");
  await expect(figure(page, "fan")).toHaveAttribute("data-rods", "3");
  await expect(figure(page, "drift")).toHaveAttribute("data-rods", "1"); // one 4.3 m rod
  expect(await travel("fan")).toBeCloseTo(0.4, 3);
  await expect.poll(() => drawn(page, "fan")).toBeGreaterThan(0.03);
  await figure(page, "fan").screenshot({ path: path.join("test-results", "shots", "rig_longhole_up.png") });
});

test("a rod change and a warning show in the picture", async ({ page }) => {
  await page.goto("/rigs?hole=2&md=1.8&state=DRILL&rods=1");
  await expect.poll(() => drawn(page, "fan")).toBeGreaterThan(0.03);
  const before = Number(await figure(page, "fan").getAttribute("data-head-travel"));
  expect(await lampPixels(page, "fan")).toBe(0);
  await expect(figure(page, "fan")).toHaveAttribute("data-warning", "false");

  // Half way through the change the head is back by a rod and the new rod is coming in.
  await page.goto("/rigs?hole=2&md=1.8&state=ROD_CHANGE&rods=1&age=30");
  await expect(figure(page, "fan")).toHaveAttribute("data-state", "ROD_CHANGE");
  await expect(figure(page, "fan")).toHaveAttribute("data-rods", "1");
  expect(before - Number(await figure(page, "fan").getAttribute("data-head-travel"))).toBeCloseTo(1.8, 3);
  await expect.poll(() => drawn(page, "fan")).toBeGreaterThan(0.03);
  await figure(page, "fan").screenshot({ path: path.join("test-results", "shots", "rig_longhole_rod_change.png") });

  // A state that warns lights the lamp on the carrier.
  await page.goto("/rigs?md=1&state=LIMIT");
  for (const [site] of KINDS) {
    await expect(figure(page, site)).toHaveAttribute("data-warning", "true");
    await expect.poll(() => lampPixels(page, site)).toBeGreaterThan(8);
  }
});
