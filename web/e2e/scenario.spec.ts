import type { Page } from "@playwright/test";

import { expect, shot, test } from "./helpers";

const input = (page: Page, path: string) => page.locator(`[data-path="${path}"]`);
const field = (page: Page, path: string) => page.locator(`[data-field="${path}"]`);
const status = (page: Page) => page.getByTestId("status");

async function openPreset(page: Page, name: string): Promise<void> {
  await page.goto("/scenario");
  await expect(page.getByTestId("preset")).toHaveValue("bench_rotary_time");
  await page.getByTestId("preset").selectOption(name);
  await expect(input(page, "name")).toHaveCount(0); // the form opens on the geology
  await expect(status(page)).toHaveAttribute("data-ok", "1");
}

test("a preset is changed in the form, run, and opens in the viewer", async ({ page }) => {
  await openPreset(page, "small_time");
  await expect(status(page)).toHaveText("문제 없음 · 공 1개");
  await expect(page.getByTestId("preview").getByTestId("scene")).toHaveAttribute("data-rock", "1");

  // A layer thickness of the geology.
  const thickness = input(page, "geology.layering.sequence.0.thickness_m");
  await expect(thickness).toHaveValue("4");
  await thickness.fill("1.5");
  await expect(status(page)).toHaveAttribute("data-ok", "1");
  await shot(page, "scenario_geology");

  // A feed setting of the equipment, with its operating limits beside it.
  await page.getByTestId("section-equipment").click();
  const feed = input(page, "equipment.0.control.feed_force_kn");
  await expect(feed).toHaveValue("130");
  await expect(field(page, "equipment.0.control.feed_force_kn").locator(".field-hint")).toContainText("한계");
  await feed.fill("110");
  await expect(status(page)).toHaveAttribute("data-ok", "1");
  await expect(page.getByTestId("limits")).toContainText("R1-A");

  // The YAML tab shows the same scenario.
  await page.getByTestId("tab-yaml").click();
  await expect(page.getByTestId("yaml")).toHaveValue(/thickness_m: 1\.5/);
  await expect(page.getByTestId("yaml")).toHaveValue(/feed_force_kn: 110/);

  await page.getByTestId("run").click();
  await expect(page).toHaveURL(/\/runs\/small_time-\d{8}-\d{6}-\w{4}/, { timeout: 60_000 });
  await expect(page.getByTestId("viewer-run-name")).toHaveText("small_time");
  await expect(page.getByTestId("tracks")).toHaveAttribute("data-rows", "60");
  // The run was made from the changed scenario.
  const runId = decodeURIComponent(new URL(page.url()).pathname.split("/").pop()!);
  const scenario = await (await page.request.get(`/api/runs/${runId}/scenario`)).text();
  expect(scenario).toMatch(/thickness_m: 1\.5/);
  expect(scenario).toMatch(/feed_force_kn: 110/);
  await page.request.delete(`/api/runs/${runId}`);
});

test("a setting outside the operating limits is marked at its input and cannot be run", async ({ page }) => {
  await openPreset(page, "small_time");
  await page.getByTestId("section-equipment").click();
  const rpm = input(page, "equipment.0.control.rpm");
  await expect(page.getByTestId("run")).toBeEnabled();
  await rpm.fill("900");
  await expect(status(page)).toHaveText("문제 1개");
  await expect(rpm).toHaveAttribute("aria-invalid", "true");
  await expect(field(page, "equipment.0.control.rpm").locator(".field-error")).toContainText("rpm");
  await expect(page.getByTestId("run")).toBeDisabled();
  await expect(page.getByTestId("problems")).toContainText("equipment.0.control.rpm");
  await expect(page.getByTestId("section-equipment").locator(".count")).toHaveText("1");
  // The limits of the last valid scenario stay beside the input.
  await expect(field(page, "equipment.0.control.rpm").locator(".field-hint")).toContainText("한계");
  await shot(page, "scenario_limit");

  await rpm.fill("90");
  await expect(status(page)).toHaveAttribute("data-ok", "1");
  await expect(rpm).toHaveAttribute("aria-invalid", "false");
  await expect(page.getByTestId("run")).toBeEnabled();

  // A problem of another section is counted on its tab.
  await page.getByTestId("section-pattern").click();
  await input(page, "pattern.rows").fill("0");
  await expect(field(page, "pattern.rows").locator(".field-error")).toBeVisible();
  await expect(page.getByTestId("section-pattern").locator(".count")).toHaveText("1");
  await expect(page.getByTestId("run")).toBeDisabled();
});

test("the form and the YAML tab edit the same scenario", async ({ page }) => {
  await openPreset(page, "small_time");
  await page.getByTestId("tab-yaml").click();
  const yaml = page.getByTestId("yaml");
  const text = await yaml.inputValue();
  expect(text).toContain("cols: 1");
  await yaml.fill(text.replace("cols: 1", "cols: 3"));
  await expect(status(page)).toHaveText("문제 없음 · 공 3개");
  await page.getByTestId("tab-form").click();
  await page.getByTestId("section-pattern").click();
  await expect(input(page, "pattern.cols")).toHaveValue("3");

  // Changing the type of the pattern keeps the collar and the length.
  await input(page, "pattern.type").selectOption("fan");
  await expect(input(page, "pattern.angles_deg")).toHaveValue("0, 15, 30");
  await expect(input(page, "pattern.collar_m.2")).toHaveValue("16");
  await expect(status(page)).toHaveText("문제 없음 · 공 3개");

  // A structure added in the form shows up in the preview and in the text.
  await page.getByTestId("section-geology").click();
  await page.getByTestId("feature-type").selectOption("fracture_zone");
  await page.getByTestId("add-feature").click();
  await expect(input(page, "geology.features.1.thickness_m")).toHaveValue("1");
  await expect(page.getByTestId("preview").getByTestId("scene-legend")).toContainText("파쇄대");
  await page.getByTestId("tab-yaml").click();
  await expect(yaml).toHaveValue(/type: fracture_zone/);

  // Text that is not YAML: the problem is listed and the form says why it is off.
  await yaml.fill("name: [unclosed\n");
  await expect(status(page)).toHaveText("문제 1개");
  await expect(page.getByTestId("problems")).toContainText("YAML");
  await page.getByTestId("tab-form").click();
  await expect(page.getByTestId("form-off")).toContainText("YAML을 읽을 수 없어");
  await expect(page.getByTestId("run")).toBeDisabled();
});

test("a saved scenario is in the preset list", async ({ page, problems }) => {
  await openPreset(page, "small_time");
  await page.getByTestId("section-pattern").click();
  await input(page, "pattern.hole_length_m").fill("2");
  await expect(status(page)).toHaveAttribute("data-ok", "1");
  await page.getByTestId("save-name").fill("kept_case");
  await page.getByTestId("save").click();
  await expect(page.getByTestId("scenario-note")).toContainText("kept_case");
  await expect(page.getByTestId("preset").locator("option", { hasText: "kept_case (저장함)" })).toHaveCount(1);

  // It is there after a reload, with the change.
  await page.reload();
  await page.getByTestId("preset").selectOption("kept_case");
  await page.getByTestId("section-pattern").click();
  await expect(input(page, "pattern.hole_length_m")).toHaveValue("2");

  // The name of an example cannot be taken.
  await page.getByTestId("save-name").fill("bench_rotary");
  await page.getByTestId("save").click();
  await expect(page.getByRole("alert")).toContainText("bench_rotary");
  // The 409 of the API shows up as a console error of the browser; it is expected here.
  problems.length = 0;
});
