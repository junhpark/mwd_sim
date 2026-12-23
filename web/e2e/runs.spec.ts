import { expect, shot, test } from "./helpers";

test("the run list shows the runs of the workspace and opens the viewer", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "실행 목록" })).toBeVisible();
  const table = page.getByTestId("runs-table");
  await expect(table.locator("tbody tr")).toHaveCount(4);

  const time = page.getByTestId("run-bench_rotary_time");
  await expect(time).toContainText("시뮬레이션");
  await expect(time).toContainText("시간 영역");
  await expect(time.locator("td").nth(3)).toHaveText("2");
  const bench = page.getByTestId("run-bench_rotary");
  await expect(bench).toContainText("준정적");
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
  // The viewer is now reachable from the top band.
  await page.getByRole("link", { name: "실행 목록" }).click();
  await expect(table).toBeVisible();
  await page.getByRole("link", { name: "보기", exact: true }).click();
  await expect(page).toHaveURL(/\/runs\/bench_rotary_time$/);
});

test("a screen path opens directly and an unknown run shows the error", async ({ page, problems }) => {
  await page.goto("/runs/drift_percussive_time");
  await expect(page.getByTestId("viewer-run-name")).toHaveText("drift_percussive_time");
  await page.goto("/runs/no-such-run");
  await expect(page.getByRole("alert")).toContainText("no-such-run");
  // The 404 of the API shows up as a console error of the browser; it is expected here.
  problems.length = 0;
});
