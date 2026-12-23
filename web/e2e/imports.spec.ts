import { readFileSync } from "node:fs";
import path from "node:path";

import { expect, shot, test } from "./helpers";

const EXAMPLES = path.resolve("..", "examples", "import");
const LOG = path.join(EXAMPLES, "vendor_time_log.csv");
const MAPPING = path.join(EXAMPLES, "mapping_time.yaml");

test("a time log is brought in, opens on the time axis and replays without truth", async ({ page }) => {
  const asked: string[] = [];
  page.on("request", (request) => asked.push(request.url()));
  await page.goto("/runs");
  await page.getByTestId("import-open").click();
  const dialog = page.getByTestId("import-dialog");
  await expect(dialog).toBeVisible();
  await expect(page.getByTestId("import-run")).toBeDisabled();
  await page.getByTestId("import-file").setInputFiles(LOG);
  await page.getByTestId("import-mapping").setInputFiles(MAPPING);
  await page.getByTestId("import-name").fill("site_time_log");
  await page.getByTestId("import-run").click();

  const result = page.getByTestId("import-result");
  await expect(result).toHaveAttribute("data-ok", "1");
  await expect(result).toContainText("가져왔습니다.");
  await expect(result).toContainText("시간 로그 1691행");
  await expect(result).toContainText("깊이 로그 60행");
  await expect(result).toContainText("검사기가 찾은 문제가 없습니다.");
  await shot(page, "import");
  // The list behind the window has the new run.
  await expect(page.locator('[data-testid^="run-site_time_log-"]')).toHaveCount(1);
  await expect(page.locator('[data-testid^="run-site_time_log-"]')).toContainText("가져온 로그");

  await page.getByTestId("import-view").click();
  await expect(page).toHaveURL(/\/runs\/site_time_log-/);
  await expect(page.getByTestId("viewer-run-name")).toHaveText("site_time_log");
  const tracks = page.getByTestId("tracks");
  await expect(tracks).toHaveAttribute("data-axis", "depth");
  await expect(tracks).toHaveAttribute("data-rows", "60");
  // No truth: the switch is off and cannot be turned on.
  await expect(page.getByTestId("truth-switch")).toBeDisabled();
  await expect(page.getByTestId("truth-switch")).not.toBeChecked();

  await page.getByTestId("axis-time").click();
  await expect(tracks).toHaveAttribute("data-axis", "time");
  await expect(tracks).toHaveAttribute("data-rows", "1691");
  const series = (await tracks.getAttribute("data-series")) ?? "";
  expect(series).toContain("p_feed_A:measured");
  expect(series).not.toContain(":truth");

  // Replay: the crosshair moves along the time log.
  const readout = page.getByTestId("cursor-readout");
  await page.getByTestId("speed").selectOption("300");
  await page.getByTestId("play").click();
  await expect(readout).toHaveAttribute("data-playing", "1");
  await expect(readout).toContainText(/\d s/, { timeout: 15_000 });
  const before = await readout.textContent();
  await expect(readout).not.toHaveText(before!, { timeout: 15_000 });
  await page.getByTestId("play").click();
  await expect(readout).toHaveAttribute("data-playing", "0");
  await shot(page, "import_replay");
  expect(asked.filter((url) => url.includes("truth"))).toEqual([]);

  const runId = decodeURIComponent(new URL(page.url()).pathname.split("/").pop()!);
  await page.request.delete(`/api/runs/${runId}`);
});

test("a mapping with a wrong unit shows as errors of the checker", async ({ page, problems }) => {
  await page.goto("/runs");
  await expect(page.getByTestId("runs-table")).toBeVisible();
  const listed = await page.locator('[data-testid^="run-"]').count();
  await page.getByTestId("import-open").click();
  // Bar values go into a column that is stored in Pa.
  const wrong = readFileSync(MAPPING, "utf8").replace(
    'p_feed_A: {source: "Feed pressure [bar]", scale: 1.0e5}',
    'p_feed_A: {source: "Feed pressure [bar]", scale: 1.0}',
  );
  expect(wrong).toContain("scale: 1.0}");
  await page.getByTestId("import-file").setInputFiles(LOG);
  await page
    .getByTestId("import-mapping")
    .setInputFiles({ name: "wrong.yaml", mimeType: "application/yaml", buffer: Buffer.from(wrong) });
  await page.getByTestId("import-run").click();

  const result = page.getByTestId("import-result");
  await expect(result).toHaveAttribute("data-ok", "0");
  await expect(result).toContainText("검사기가 오류 1개를 찾았습니다. 기록은 만들지 않았습니다.");
  const finding = page.getByTestId("import-findings").locator("tbody tr");
  await expect(finding).toHaveCount(1);
  await expect(finding).toHaveAttribute("data-severity", "error");
  await expect(finding).toContainText("unit");
  await expect(finding).toContainText("p_feed_A");
  await expect(finding).toContainText("stored in Pa");
  await expect(page.getByTestId("import-keep")).toBeVisible();
  await expect(page.getByTestId("import-view")).toHaveCount(0);
  await shot(page, "import_errors");

  // A mapping that is not one is refused before anything is read.
  await page
    .getByTestId("import-mapping")
    .setInputFiles({ name: "bad.yaml", mimeType: "application/yaml", buffer: Buffer.from("columns: {}\n") });
  await expect(result).toHaveCount(0);
  await page.getByTestId("import-run").click();
  const failure = page.getByTestId("import-failure");
  await expect(failure).toHaveAttribute("data-code", "invalid_mapping");
  await expect(failure).toContainText("대응표를 읽을 수 없습니다.");
  await expect(failure).toContainText("rig_config");
  problems.length = 0; // the 422 shows as a console error of the browser

  await page.getByTestId("import-dialog").getByRole("button", { name: "닫기" }).last().click();
  await expect(page.getByTestId("import-dialog")).toHaveCount(0);
  await expect(page.locator('[data-testid^="run-"]')).toHaveCount(listed);
});
