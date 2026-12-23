import { expect, shot, test } from "./helpers";

test("the list of records shows the runs of the workspace and opens the viewer", async ({ page }) => {
  await page.goto("/runs");
  await expect(page.getByRole("heading", { name: "천공 기록" })).toBeVisible();
  const table = page.getByTestId("runs-table");
  // The runs that the server of the tests made (other tests may have left records).
  for (const name of ["bench_rotary_time", "drift_percussive_time", "bench_rotary", "imported", "imported_time"]) {
    await expect(page.getByTestId(`run-${name}`)).toBeVisible();
  }

  const time = page.getByTestId("run-bench_rotary_time");
  await expect(time).toContainText("시뮬레이션");
  await expect(time).toContainText("실시간 계산");
  await expect(time.locator("td").nth(3)).toHaveText("2");
  const bench = page.getByTestId("run-bench_rotary");
  await expect(bench).toContainText("빠른 계산");
  await expect(bench.locator("td").nth(3)).toHaveText("96");
  const imported = page.getByTestId("run-imported");
  await expect(imported).toContainText("가져온 로그");
  await expect(imported.locator("td").nth(4)).toHaveText("없음"); // no truth data

  await expect(page.getByText(/^v\d+\.\d+/)).toBeVisible(); // /api/meta was read
  // The build of the screen is named at the bottom: its version and, in a checkout, the commit.
  await expect(page.getByTestId("build")).toHaveText(/^화면 빌드 \d+\.\d+\.\d+( · [0-9a-f]{7,})?$/);
  await shot(page, "runs");

  await time.getByRole("link", { name: "열기" }).click();
  await expect(page).toHaveURL(/\/runs\/bench_rotary_time$/);
  await expect(page.getByTestId("viewer-run-name")).toHaveText("bench_rotary_time");
  // The analysis screens are behind one entry of the top band; the viewer is among
  // them once a record has been opened.
  const analysis = page.getByTestId("nav-analysis");
  await expect(analysis).toHaveClass(/active/);
  await analysis.click();
  const menu = page.getByTestId("analysis-menu");
  await expect(menu.getByRole("menuitem")).toHaveText([
    "천공 기록",
    "기록 보기",
    "현장 설정",
    "운전 방법 비교",
  ]);
  await menu.getByRole("menuitem", { name: "천공 기록" }).click();
  await expect(table).toBeVisible();
  await expect(menu).toHaveCount(0); // the menu closes when a screen is chosen
  await analysis.click();
  await page.getByRole("menuitem", { name: "기록 보기" }).click();
  await expect(page).toHaveURL(/\/runs\/bench_rotary_time$/);
  // Escape and a click outside close the menu.
  await analysis.click();
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await analysis.click();
  await page.getByTestId("viewer-run-name").click();
  await expect(menu).toHaveCount(0);
});

test("a screen path opens directly and an unknown run shows the error", async ({ page, problems }) => {
  await page.goto("/runs/drift_percussive_time");
  await expect(page.getByTestId("viewer-run-name")).toHaveText("drift_percussive_time");
  await page.goto("/runs/no-such-run");
  await expect(page.getByRole("alert")).toContainText("no-such-run");
  // The 404 of the API shows up as a console error of the browser; it is expected here.
  problems.length = 0;
});
