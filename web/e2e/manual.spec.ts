import type { Page } from "@playwright/test";

import { expect, shot, test } from "./helpers";

const screen = (page: Page) => page.getByTestId("manual");

/** Mean of a few readings of the penetration rate number. */
async function rate(page: Page): Promise<number> {
  const values: number[] = [];
  for (let i = 0; i < 6; i++) {
    values.push(Number.parseFloat(await page.getByTestId("value-rop_m_s").innerText()));
    await page.waitForTimeout(110);
  }
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

async function removeRun(page: Page): Promise<string> {
  // The viewer has read the run before it is removed.
  await expect(page.getByTestId("tracks")).toBeVisible();
  const runId = decodeURIComponent(new URL(page.url()).pathname.split("/").pop()!);
  await page.request.delete(`/api/runs/${runId}`);
  return runId;
}

test("a hole is drilled by hand and kept as a manual run", async ({ page }) => {
  await page.goto("/manual");
  await page.getByTestId("manual-preset").selectOption("small_time");
  await page.getByTestId("manual-truth").check();
  await shot(page, "manual_setup");
  await page.getByTestId("manual-open").click();
  await expect(page).toHaveURL(/\/manual\/[0-9a-f]{12}$/);

  // Nothing moves before the start.
  await expect(screen(page)).toHaveAttribute("data-running", "0");
  await expect(page.getByTestId("manual-hole")).toHaveText("H001");
  await expect(page.getByTestId("manual-time")).toHaveText("0:00");
  await expect(page.getByTestId("truth-badge")).toHaveText("정답 보기 켬");
  await expect(page.getByTestId("rock-strip").locator("div").first()).toBeVisible();
  await expect(page.getByTestId("plan-feed_pressure_bar")).toContainText("계획값");

  await page.getByTestId("speed-20").click();
  await page.getByTestId("run-toggle").click();
  await expect(screen(page)).toHaveAttribute("data-state", "DRILL", { timeout: 20_000 });
  await page.getByTestId("speed-5").click();
  await expect(page.getByTestId("speed-5")).toHaveClass(/on/);
  await expect.poll(() => rate(page)).toBeGreaterThan(0.8);
  const before = await rate(page);
  await expect(page.getByTestId("true-bottom")).toHaveCount(1);

  // Less feed: the penetration rate falls.
  await page.getByTestId("set-feed_pressure_bar").fill("86");
  await expect(page.getByTestId("plan-feed_pressure_bar")).toHaveText("직접 설정");
  const set = page.getByTestId("events").locator('[data-kind="command"][data-type="set"]');
  await expect(set).toHaveAttribute("data-taken", "1");
  await expect.poll(() => rate(page), { timeout: 15_000 }).toBeLessThan(before * 0.85);
  await expect(page.getByTestId("command-count")).toContainText("받은 명령 1개");

  // The closed intervals pile up in the depth log below.
  const rows = Number(await page.getByTestId("manual-log").getAttribute("data-rows"));
  expect(rows).toBeGreaterThan(3);
  await expect(page.getByTestId("manual-log").getByTestId("tracks")).toHaveAttribute("data-axis", "depth");

  // Flush only: the state changes and the event shows as going on.
  await page.getByTestId("cmd-flush_only").click();
  await expect(screen(page)).toHaveAttribute("data-state", "FLUSH_ONLY");
  await expect(page.getByTestId("manual-state")).toHaveText("세척만");
  await expect(page.getByTestId("events").locator('[data-open="flush_only"]')).toBeVisible();
  await shot(page, "manual");

  // Finishing keeps the run; it opens in the viewer and is in the list as a manual run.
  await page.getByTestId("finish").click();
  await expect(page).toHaveURL(/\/runs\/small_time-\d{8}-\d{6}-\w{4}/);
  await expect(page.getByTestId("viewer-run-name")).toHaveText("small_time");
  const runId = decodeURIComponent(new URL(page.url()).pathname.split("/").pop()!);
  await page.goto("/runs");
  const row = page.locator("tr", { hasText: runId });
  await expect(row.locator(".badge-manual")).toBeVisible();
  const scenario = await (await page.request.get(`/api/runs/${runId}/scenario`)).text();
  expect(scenario).toMatch(/type: flush_only/);
  expect(scenario).toMatch(/feed_pressure_bar: 86/);
  await page.request.delete(`/api/runs/${runId}`);
});

test("without truth only measurements show; holes follow one another", async ({ page }) => {
  const preset = await (await page.request.get("/api/presets/small_time")).json();
  const yaml = (preset.yaml as string).replace("cols: 1", "cols: 2");
  const made = await page.request.post("/api/sessions", { data: { yaml, truth: false } });
  const { session_id: id } = await made.json();
  await page.goto(`/manual/${id}`);

  await expect(page.getByTestId("truth-badge")).toHaveText("정답 보기 끔");
  await expect(page.getByTestId("depthbar")).toHaveAttribute("data-truth", "0");
  await expect(page.getByTestId("rock-strip")).toHaveCount(0);
  await expect(page.getByTestId("true-bottom")).toHaveCount(0);

  // A mode that needs a target is applied with it.
  await page.getByTestId("mode").selectOption("const_rop");
  await expect(page.getByTestId("mode-apply")).toBeDisabled();
  await page.getByTestId("mode-target").fill("0.6");
  await page.getByTestId("mode-apply").click();
  await page.getByTestId("run-toggle").click();
  await expect(page.getByTestId("mode-now")).toContainText("천공속도 일정");

  // A command that the state does not take is listed as dropped.
  await page.getByTestId("cmd-reenter").click();
  const dropped = page.getByTestId("events").locator('[data-kind="command"][data-type="reenter"]');
  await expect(dropped).toHaveAttribute("data-taken", "0");
  await expect(page.getByTestId("command-count")).toContainText("버린 명령 1개");

  await page.getByTestId("speed-max").click();
  await expect(page.getByTestId("hole-done")).toContainText("H001", { timeout: 30_000 });
  await expect(page.getByTestId("hole-done")).toContainText("남은 공 1개");
  await expect(page.getByTestId("run-toggle")).toBeDisabled();
  await expect(page.getByTestId("true-bottom")).toHaveCount(0);
  await shot(page, "manual_no_truth");

  await page.getByTestId("next-hole").click();
  await expect(page.getByTestId("manual-hole")).toHaveText("H002");
  await expect(page.getByTestId("hole-done")).toHaveCount(0);
  await expect.poll(async () => Number(await page.getByTestId("manual-log").getAttribute("data-rows"))).toBeGreaterThan(2);

  // The screen comes back to the same session after a reload; the hole waits meanwhile.
  await page.reload();
  await expect(page.getByTestId("manual-hole")).toHaveText("H002");
  await expect(screen(page)).toHaveAttribute("data-running", "0");
  expect(Number(await page.getByTestId("manual-log").getAttribute("data-rows"))).toBeGreaterThan(2);

  await page.getByTestId("finish").click();
  await expect(page).toHaveURL(/\/runs\/small_time-/);
  const runId = await removeRun(page);
  expect(runId).toContain("small_time");
});

test("a session that is not there says so", async ({ page }) => {
  await page.goto("/manual/000000000000");
  await expect(page.getByTestId("manual-link")).toHaveAttribute("data-link", "gone");
  await expect(page.getByRole("alert")).toContainText("세션이 없습니다");
  await page.getByRole("button", { name: "새 세션" }).click();
  await expect(page.getByTestId("manual-setup")).toBeVisible();
});
