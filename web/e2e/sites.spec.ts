import { endDrill, expect, shot, test } from "./helpers";

// Words of the code and the documents that the site screen and the drill screen do
// not use (docs/PHASE5.md, design 7: the left column, and "engine", "YAML", "seed").
export const INNER_WORDS = [
  "시나리오",
  "프리셋",
  "실행",
  "수동 조작",
  "전략 비교",
  "준정적",
  "시간 영역",
  "정답",
  "측정 자료",
  "표본",
  "품질 비트",
  "설정판",
  "엔진",
  "YAML",
  "시드",
  "truth",
];

test("the first screen shows the four sites and what the scenario of each says", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "현장 선택" })).toBeVisible();
  const cards = page.getByTestId("site-cards").locator("button");
  await expect(cards).toHaveCount(4);
  await expect(cards.locator(".site-card-title")).toHaveText([
    "노천 벤치 · 회전식",
    "갱내 막장 · 탑해머",
    "노천 벤치 · DTH",
    "갱내 장공 · 부채꼴",
  ]);
  // The values come from the scenarios: method, rig, holes and their lengths.
  await expect(cards.nth(0)).toContainText("회전식");
  await expect(cards.nth(0)).toContainText("공 2개 · 15 m");
  await expect(cards.nth(1)).toContainText("갱내 점보");
  await expect(cards.nth(2)).toContainText("공 3개 · 8 m");
  await expect(cards.nth(3)).toContainText("갱내 장공기");
  await expect(cards.nth(3)).toContainText("공 5개 · 6~7.5 m");
  // One picture for each kind of site.
  await expect(cards.locator("svg.pictogram")).toHaveCount(4);
  expect(await cards.locator("svg.pictogram").evaluateAll((all) => all.map((svg) => svg.getAttribute("data-kind")))).toEqual(
    ["bench", "drift", "bench", "fan"],
  );

  // A card shows its summary and what to watch; the choices start at "auto" and "hidden".
  const detail = page.getByTestId("site-detail");
  await expect(page.getByTestId("site-title")).toHaveText("노천 벤치 · 회전식");
  await page.getByTestId("site-card-bench_dth").click();
  await expect(page.getByTestId("site-title")).toHaveText("노천 벤치 · DTH");
  await expect(detail).toContainText("8 m 수직공 3개");
  await expect(page.getByTestId("site-watch").locator("li")).toHaveCount(2);
  await expect(page.getByTestId("site-drive-auto")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("site-rock-hidden")).toHaveAttribute("aria-checked", "true");
  await page.getByTestId("site-drive-manual").click();
  await expect(detail).toContainText("직접 맞추며 뚫습니다");

  // A "?" says what a term is; Escape puts it away.
  await detail.getByRole("button", { name: "풀이" }).first().click();
  await expect(detail.getByRole("note")).toContainText("공 안의 해머");
  await page.keyboard.press("Escape");
  await expect(detail.getByRole("note")).toHaveCount(0);

  // A scenario kept in the workspace can be chosen as well, and the last records are listed.
  await page.getByTestId("site-saved-small_time").click();
  await expect(page.getByTestId("site-title")).toHaveText("small_time");
  const recent = page.getByTestId("sites-recent").locator("li");
  expect(await recent.count()).toBeGreaterThanOrEqual(4);
  expect(await recent.count()).toBeLessThanOrEqual(5);
  await expect(page.getByTestId("site-custom")).toHaveAttribute("href", "/scenario");

  // Drilling and the result are not there yet.
  await expect(page.locator(".nav-item.disabled")).toHaveText(["천공", "결과"]);
  await shot(page, "sites");
});

test("the site screen speaks the language of the site", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("site-cards").locator("button")).toHaveCount(4);
  // Every card and every help text, one after the other.
  const seen: string[] = [];
  for (const id of ["bench_rotary", "drift_percussive", "bench_dth", "fan_longhole"]) {
    await page.getByTestId(`site-card-${id}`).click();
    for (const help of await page.getByTestId("site-detail").getByRole("button", { name: "풀이" }).all()) {
      await help.click();
      seen.push(await page.getByTestId("site-detail").innerText());
      await page.keyboard.press("Escape");
    }
  }
  seen.push(await page.locator(".topbar").innerText());
  seen.push(await page.getByTestId("site-cards").innerText());
  const text = seen.join("\n");
  expect(INNER_WORDS.filter((word) => text.includes(word))).toEqual([]);
});

test("a card and 'start' open a session that drills at once", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("site-card-drift_percussive").click();
  await page.getByTestId("site-start").click();
  await expect(page).toHaveURL(/\/drill\/[0-9a-f]{12}$/);

  const drill = page.getByTestId("drill");
  await expect(drill).toHaveAttribute("data-running", "true");
  await expect(page.getByTestId("drill-title")).toHaveText("갱내 막장 · 탑해머");
  await expect(page.getByTestId("drill-hole")).toHaveText("공 1/6 (H001)");
  // The card's speed, and the clock and the depth move.
  await expect(page.getByTestId("drill-speed-5")).toHaveAttribute("aria-checked", "true");
  await expect(drill).toHaveAttribute("data-state", "DRILL", { timeout: 30_000 });
  await expect(page.getByTestId("drill-state")).toHaveText("천공 중");
  const depth = async () => Number(await page.getByTestId("drill-depth").textContent());
  await expect.poll(depth).toBeGreaterThan(0.05);
  const before = await depth();
  await expect.poll(depth).toBeGreaterThan(before);
  // "Drilling" of the top band is lit and leads back here.
  const url = page.url();
  await expect(page.locator(".nav-item.active")).toHaveText("천공");
  const text = (await drill.innerText()) + (await page.locator(".topbar").innerText());
  expect(INNER_WORDS.filter((word) => text.includes(word))).toEqual([]);
  await shot(page, "drill-frame");

  // Pausing holds the clock; a reload comes back to the same session and does not start it.
  await page.getByTestId("drill-pause").click();
  await expect(drill).toHaveAttribute("data-running", "false");
  await expect(page.getByTestId("drill-state")).toHaveText("멈춤");
  await page.reload();
  await expect(page.getByTestId("drill")).toHaveAttribute("data-running", "false");
  await expect(page.getByTestId("drill-hole")).toHaveText("공 1/6 (H001)");
  expect(await depth()).toBeGreaterThanOrEqual(before);
  await page.getByRole("link", { name: "현장 선택" }).click();
  await expect(page.getByTestId("site-cards")).toBeVisible();
  await page.getByRole("link", { name: "천공", exact: true }).click();
  await expect(page).toHaveURL(url);
  await expect(page.getByTestId("drill-hole")).toHaveText("공 1/6 (H001)");
  await endDrill(page);
});

test("driving by hand starts at the pace of an operator, and rock can be shown from the start", async ({ page }) => {
  const posted: unknown[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/api/sessions")) posted.push(request.postDataJSON());
  });
  await page.goto("/");
  await page.getByTestId("site-card-bench_dth").click();
  await page.getByTestId("site-drive-manual").click();
  await page.getByTestId("site-rock-shown").click();
  await page.getByTestId("site-start").click();
  const drill = page.getByTestId("drill");
  await expect(drill).toHaveAttribute("data-running", "true");
  await expect(drill).toHaveAttribute("data-drive", "manual");
  await expect(page.getByTestId("drill-speed-1")).toHaveAttribute("aria-checked", "true");
  expect(posted).toEqual([{ site: "bench_dth", truth: true }]);
  await endDrill(page);
});

test("a session that is gone says so and leads back to the sites", async ({ page, problems }) => {
  await page.goto("/drill/000000000000");
  await expect(page.getByTestId("drill-link")).toHaveAttribute("data-link", "gone");
  await page.getByRole("link", { name: "현장 선택으로" }).click();
  await expect(page.getByTestId("site-cards")).toBeVisible();
  await expect(page.locator(".nav-item.disabled")).toHaveText(["천공", "결과"]);
  problems.length = 0; // the refused websocket shows up in the console
});
