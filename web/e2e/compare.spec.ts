import { expect, shot, test } from "./helpers";

test("strategies are compared in the same rock: table, bars and the same hole", async ({ page }) => {
  await page.goto("/compare");
  // The builder starts from the example: constant feed against two other modes.
  await expect(page.getByTestId("compare-example")).toHaveValue("bench_modes");
  await expect(page.getByTestId("compare-base")).toHaveValue("bench_rotary_time");
  await expect(page.getByTestId("variant")).toHaveCount(2);
  await expect(page.getByTestId("variant-name").first()).toHaveValue("const_rop");

  // A short scenario as the base, and a third variant.
  await page.getByTestId("compare-base").selectOption("small_time");
  await page.getByTestId("compare-name").fill("e2e_modes");
  await page.getByTestId("add-variant").click();
  const third = page.getByTestId("variant").nth(2);
  await expect(third.getByTestId("change-path")).toHaveValue("equipment.0.control.rpm");
  await expect(third).toHaveAttribute("data-problem", "value");
  await expect(page.getByTestId("compare-run")).toBeDisabled();
  await third.getByTestId("change-value").fill("80");
  await third.getByTestId("variant-name").fill("base");
  await expect(third.locator(".field-error")).toContainText("기준 현장 설정의 이름");
  await third.getByTestId("variant-name").fill("slow");
  await third.getByTestId("add-change").click();
  await third.getByTestId("change-path").nth(1).fill("geology.layering.dip_deg");
  await third.getByTestId("change-value").nth(1).fill("3");
  await expect(third.locator(".field-error")).toContainText("바꿀 수 없습니다");
  await third.getByRole("button", { name: "변경 지우기" }).nth(1).click();
  await expect(third).toHaveAttribute("data-problem", "");
  await shot(page, "compare_builder");

  await page.getByTestId("compare-run").click();
  await expect(page).toHaveURL(/\/compare\/e2e_modes-\d{8}-\d{6}-\w{4}/, { timeout: 60_000 });

  // One row per run: the scenario as it is and the three variants.
  const rows = page.getByTestId("compare-row");
  await expect(rows).toHaveCount(4);
  await expect(rows.first()).toContainText("기준");
  await expect(rows.nth(1)).toContainText("control.mode = const_rop");
  await expect(rows.nth(3)).toContainText("control.rpm = 80");
  const lengths = await rows.locator('[data-metric="new_length_m"]').allInnerTexts();
  expect(lengths).toEqual(["3", "3", "3", "3"]); // the same hole in every run
  const rates = await rows.locator('[data-metric="productivity_drilling_m_per_h"]').allInnerTexts();
  expect(new Set(rates).size).toBe(4);
  await expect(page.locator('[data-metric="wear_per_m"]')).toHaveCount(0);

  // Bars of the chosen figure: the longest is the largest value.
  const bars = page.getByTestId("bar");
  await expect(bars).toHaveCount(4);
  const shares = async () => (await bars.evaluateAll((list) => list.map((bar) => Number((bar as HTMLElement).dataset.share))));
  expect(Math.max(...(await shares()))).toBe(1);
  const first = await shares();
  await page.getByTestId("bar-metric").selectOption("energy_kwh_per_m");
  await expect(page.getByTestId("compare-bars")).toHaveAttribute("data-metric", "energy_kwh_per_m");
  expect(await shares()).not.toEqual(first);

  // The log of the same hole, one line per run.
  const overlay = page.getByTestId("compare-overlay");
  await expect(overlay).toHaveAttribute("data-hole", "H001");
  await expect(overlay.getByTestId("overlay-legend")).toContainText("const_rop");
  const tracks = overlay.getByTestId("tracks");
  await expect(tracks).toHaveAttribute("data-axis", "depth");
  const series = (await tracks.getAttribute("data-series")) ?? "";
  for (const name of ["base", "const_rop", "rot_pressure_feed", "slow"]) expect(series).toContain(`${name}:variant`);
  await shot(page, "compare");

  // The wear needs truth data.
  await page.getByTestId("compare-truth").check();
  await expect(rows.locator('[data-metric="wear_per_m"]')).toHaveCount(4);

  // A run that is removed leaves its row; the comparison stays in the list.
  const compareId = decodeURIComponent(new URL(page.url()).pathname.split("/").pop()!);
  const data = await (await page.request.get(`/api/compare/${compareId}`)).json();
  await page.request.delete(`/api/runs/${data.rows[3].run_id}`);
  await page.reload();
  await expect(rows.nth(3)).toHaveAttribute("data-missing", "1");
  await expect(rows.nth(3)).toContainText("지워졌습니다");
  await page.getByTestId("compare-select").selectOption("");
  await expect(page.getByTestId("compare-builder")).toBeVisible();
  await expect(page.getByTestId("compare-select").locator("option", { hasText: "e2e_modes" })).toHaveCount(1);
  for (const row of data.rows.slice(0, 3)) await page.request.delete(`/api/runs/${row.run_id}`);
});

test("a comparison that is not there says so", async ({ page, problems }) => {
  await page.goto("/compare/nothing-here");
  await expect(page.getByTestId("compare")).toContainText("찾을 수 없습니다");
  // The 404 of the API shows up as a console error of the browser; it is expected here.
  problems.length = 0;
});
