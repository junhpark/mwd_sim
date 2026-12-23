// Showing the cockpit to an audience (docs/PHASE5.md, design 8): the keys,
// presentation mode, the captions of events, starting again, and no request that
// leaves the machine.

import type { Page } from "@playwright/test";

import { endDrill, expect, INNER_WORDS, shot, test } from "./helpers";

const scene = (page: Page) => page.getByTestId("scene");
const drill = (page: Page) => page.getByTestId("drill");
const app = (page: Page) => page.locator(".app");

/** The requests of the page that go to another place than its own server. */
function outsideRequests(page: Page): () => string[] {
  const seen: string[] = [];
  page.on("request", (request) => seen.push(request.url()));
  page.on("websocket", (socket) => seen.push(socket.url()));
  return () => {
    const own = new URL(page.url()).host;
    return seen.filter((url) => !/^(data|blob|about):/.test(url) && new URL(url).host !== own);
  };
}

async function open(page: Page, site: string): Promise<void> {
  await page.goto("/");
  await page.getByTestId(`site-card-${site}`).click();
  await page.getByTestId("site-start").click();
  await expect(drill(page)).toHaveAttribute("data-running", "true");
}

/** Every caption that shows from now on is noted: its kind and type. */
async function noteCaptions(page: Page): Promise<() => Promise<string[]>> {
  await page.evaluate(() => {
    const noted: string[] = [];
    (window as unknown as { captions: string[] }).captions = noted;
    const look = () => {
      const caption = document.querySelector<HTMLElement>('[data-testid="caption"]');
      const name = caption ? `${caption.dataset.kind}:${caption.dataset.type}` : null;
      if (name && noted[noted.length - 1] !== name) noted.push(name);
    };
    new MutationObserver(look).observe(document.body, { childList: true, subtree: true, attributes: true });
  });
  return () => page.evaluate(() => (window as unknown as { captions: string[] }).captions);
}

test("every key does its work, and none is listened to in an input field", async ({ page }) => {
  test.setTimeout(120_000);
  const outside = outsideRequests(page);
  await open(page, "fan_longhole");
  await expect(scene(page)).toHaveAttribute("data-state", "DRILL", { timeout: 30_000 });

  // Space: pause and start.
  await page.keyboard.press("Space");
  await expect(drill(page)).toHaveAttribute("data-running", "false");
  await page.keyboard.press("Space");
  await expect(drill(page)).toHaveAttribute("data-running", "true");

  // 1 to 5: the speeds in their order.
  for (const [key, speed] of [["2", "5"], ["3", "20"], ["4", "60"], ["1", "1"]] as const) {
    await page.keyboard.press(key);
    await expect(page.getByTestId(`drill-speed-${speed}`)).toHaveAttribute("aria-checked", "true");
  }

  // R: rock view goes round.
  for (const view of ["drilled", "all", "hidden"]) {
    await page.keyboard.press("r");
    await expect(page.getByTestId(`rock-${view}`)).toHaveAttribute("aria-checked", "true");
    await expect(scene(page)).toHaveAttribute("data-rock", view);
    // (The rock has come before the next press: a request that is still under way when
    // the rock is hidden again is refused by the server, which the browser notes.)
    await expect(scene(page)).toHaveAttribute("data-rock-drawn", String(view !== "hidden"));
  }
  // C: the cameras go round.
  for (const camera of ["seat", "wide", "section"]) {
    await page.keyboard.press("c");
    await expect(scene(page)).toHaveAttribute("data-camera", camera);
  }

  // ?: the help of the keys; Esc closes it.
  await page.keyboard.press("r"); // (with the rock and its legend on the screen, for the words below)
  await expect(page.getByTestId("rock-legend")).toBeVisible();
  await page.keyboard.press("?");
  await expect(page.getByTestId("key-help")).toContainText("암반 보기: 가림 → 뚫은 곳 → 전체");
  // The screen speaks the language of the site here too (design 7).
  const words = await drill(page).innerText();
  expect(INNER_WORDS.filter((word) => words.includes(word))).toEqual([]);
  await page.keyboard.press("r");
  await page.keyboard.press("r");
  await expect(scene(page)).toHaveAttribute("data-rock", "hidden");
  await expect(page.getByTestId("key-help")).toContainText("배속 1×, 5×, 20×, 60×, 최대");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("key-help")).toHaveCount(0);
  await page.getByTestId("help").click();
  await expect(page.getByTestId("key-help")).toBeVisible();
  await page.keyboard.press("?");
  await expect(page.getByTestId("key-help")).toHaveCount(0);

  // F: presentation mode hides the top band; Esc or F leaves it.
  await expect(page.locator("header.topbar")).toBeVisible();
  await page.keyboard.press("f");
  await expect(app(page)).toHaveClass(/presenting/);
  await expect(page.locator("header.topbar")).toBeHidden();
  await expect(page.getByTestId("build")).toBeHidden();
  await expect(page.getByTestId("present")).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");
  await expect(app(page)).not.toHaveClass(/presenting/);
  await expect(page.locator("header.topbar")).toBeVisible();
  await page.keyboard.press("f");
  await expect(app(page)).toHaveClass(/presenting/);
  await page.keyboard.press("f");
  await expect(app(page)).not.toHaveClass(/presenting/);

  // In an input field the keys are text: nothing of the screen changes.
  const field = page.getByTestId("duration");
  await field.focus();
  for (const key of ["r", "c", "f", "n", "Space", "5", "?"]) await field.press(key);
  await expect(scene(page)).toHaveAttribute("data-rock", "hidden");
  await expect(scene(page)).toHaveAttribute("data-camera", "section");
  await expect(app(page)).not.toHaveClass(/presenting/);
  await expect(drill(page)).toHaveAttribute("data-running", "true");
  await expect(page.getByTestId("drill-speed-1")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("key-help")).toHaveCount(0);
  await page.getByTestId("mode").focus(); // a list of choices takes the keys too
  await page.keyboard.press("f");
  await expect(app(page)).not.toHaveClass(/presenting/);

  // The space bar on a button does not press that button as well.
  await page.getByTestId("camera-seat").click();
  await page.keyboard.press("Space");
  await expect(drill(page)).toHaveAttribute("data-running", "false");
  await expect(scene(page)).toHaveAttribute("data-camera", "seat");
  await page.keyboard.press("Space");
  await expect(drill(page)).toHaveAttribute("data-running", "true");

  // N: the next hole, once this one is over.
  await page.getByTestId("auto-next").uncheck();
  await page.locator("body").click({ position: { x: 5, y: 300 } }); // off the check box
  await page.keyboard.press("n"); // not while the hole is drilled
  await expect(page.getByTestId("drill-hole")).toHaveText("공 1/5 (H001)");
  await page.keyboard.press("5");
  await expect(page.getByTestId("drill-speed-max")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("hole-over")).toContainText("H001 끝", { timeout: 60_000 });
  await page.keyboard.press("Space"); // a hole that is over does not start again
  await expect(drill(page)).toHaveAttribute("data-hole", "H001");
  await page.keyboard.press("n");
  await expect(page.getByTestId("drill-hole")).toHaveText("공 2/5 (H002)");

  expect(outside()).toEqual([]);
  await endDrill(page);
});

test("captions: events of the log always, events of the rock only with rock view on", async ({ page }) => {
  test.setTimeout(120_000);
  const outside = outsideRequests(page);
  const frames: string[] = [];
  page.on("websocket", (socket) => socket.on("framereceived", (frame) => frames.push(String(frame.payload))));
  await page.goto("/");
  await page.getByTestId("site-card-bench_rotary").click();
  await expect(page.getByTestId("site-rock-hidden")).toHaveAttribute("aria-checked", "true");
  await page.getByTestId("site-start").click();
  const captions = await noteCaptions(page);
  const depth = async () => Number(await page.getByTestId("drill-depth").textContent());

  // The first event of the hole comes as a caption with its name and depth, and goes.
  const caption = page.getByTestId("caption");
  await expect(caption).toHaveAttribute("data-type", "collar", { timeout: 30_000 });
  await expect(caption).toHaveText(/칼라링\s*0\.00 m/);
  await expect(caption).toHaveCount(0, { timeout: 8_000 });

  // Rock view off: the hole passes a change of the rock and no caption names it.
  await page.keyboard.press("4");
  await expect.poll(depth, { timeout: 60_000 }).toBeGreaterThan(4.6);
  await page.keyboard.press("Space");
  await expect(drill(page)).toHaveAttribute("data-running", "false");
  expect((await captions()).filter((name) => name.startsWith("truth:"))).toEqual([]);
  expect(frames.filter((frame) => frame.includes("truth_event"))).toEqual([]);

  // Rock view on: the next change of the rock is named, marked as the real rock.
  await page.keyboard.press("r");
  await expect(scene(page)).toHaveAttribute("data-rock", "drilled");
  await page.keyboard.press("3");
  await page.keyboard.press("Space");
  await expect.poll(async () => (await captions()).filter((name) => name.startsWith("truth:")).length, { timeout: 60_000 }).toBeGreaterThan(0);
  expect(frames.filter((frame) => frame.includes("truth_event")).length).toBeGreaterThan(0);
  expect((await captions()).some((name) => name.startsWith("event:"))).toBe(true);
  // Hidden again: a caption of the rock that is on the screen goes at once.
  await page.keyboard.press("r");
  await page.keyboard.press("r");
  await expect(scene(page)).toHaveAttribute("data-rock", "hidden");
  await expect(page.locator('[data-testid="caption"][data-kind="truth"]')).toHaveCount(0);

  expect(outside()).toEqual([]);
  await endDrill(page);
});

test("from the start again: the same site in a new session, the old one thrown away", async ({ page }) => {
  await open(page, "drift_percussive");
  const first = new URL(page.url()).pathname.split("/").pop()!;
  const runs = async () => ((await (await page.request.get("/api/runs")).json()).runs as unknown[]).length;
  const before = await runs();
  await page.keyboard.press("3");
  const depth = async () => Number(await page.getByTestId("drill-depth").textContent());
  await expect.poll(depth, { timeout: 30_000 }).toBeGreaterThan(0.3);

  // The button asks once more before it throws the hole away.
  const restart = page.getByTestId("drill-restart");
  await expect(restart).toHaveText("처음부터 다시");
  await restart.click();
  await expect(restart).toHaveAttribute("data-armed", "true");
  await expect(restart).toHaveText("한 번 더 누르면 다시 시작");
  expect(new URL(page.url()).pathname.split("/").pop()).toBe(first);
  await restart.click();
  await expect(page).not.toHaveURL(new RegExp(`${first}$`));
  await expect(page).toHaveURL(/\/drill\/[0-9a-f]{12}$/);
  await expect(drill(page)).toHaveAttribute("data-running", "true");
  await expect(page.getByTestId("drill-hole")).toHaveText("공 1/6 (H001)");
  await expect(page.getByTestId("drill-clock")).toHaveText(/^0:0\d$/);
  await expect(scene(page)).toHaveAttribute("data-rock", "hidden");
  // The first session is gone and has left no record.
  expect((await page.request.post(`/api/sessions/${first}/finish`)).status()).toBe(404);
  expect(await runs()).toBe(before);
  await endDrill(page);
});

for (const size of [
  { width: 1366, height: 768 },
  { width: 1920, height: 1080 },
]) {
  test(`presentation mode at ${size.width}×${size.height}: the cockpit fills the window on one top line`, async ({ page }) => {
    test.setTimeout(120_000);
    const outside = outsideRequests(page);
    await page.setViewportSize(size);
    await open(page, "fan_longhole");
    await page.keyboard.press("f");
    await page.keyboard.press("r");
    await expect(app(page)).toHaveClass(/presenting/);
    await page.keyboard.press("3");
    await expect(page.getByTestId("caption")).toHaveAttribute("data-type", "rod_change", { timeout: 60_000 });
    await expect(page.getByTestId("caption")).toHaveText(/로드 교체\s*1\.80 m/);
    await expect(scene(page)).toHaveAttribute("data-rock-drawn", "true");
    // The screen is the whole window; the top line is one line and nothing is cut off.
    const box = (await drill(page).boundingBox())!;
    expect(box.y).toBe(0);
    expect(Math.round(box.height)).toBe(size.height);
    const head = await page.locator(".console-head").evaluate((element) => {
      const rect = element.getBoundingClientRect();
      const ends = [...element.children].map((child) => child.getBoundingClientRect());
      return { height: rect.height, right: Math.max(...ends.map((end) => end.right)), lines: new Set(ends.map((end) => Math.round(end.top + end.height / 2))).size };
    });
    expect(head.height).toBeLessThan(80);
    expect(head.right).toBeLessThanOrEqual(size.width);
    expect(head.lines).toBeLessThanOrEqual(2); // centres of the items, within a pixel
    const foot = await page.locator(".console-foot").evaluate((element) => [element.scrollWidth, element.clientWidth]);
    expect(foot[0]).toBeLessThanOrEqual(foot[1]!);
    await shot(page, `present_${size.width}`);
    expect(outside()).toEqual([]);
    await endDrill(page);
  });
}

test("the keys and presentation mode work on a replay", async ({ page }) => {
  const outside = outsideRequests(page);
  const replay = page.getByTestId("replay");
  await page.goto("/replay/bench_rotary_time");
  await expect(replay).toHaveAttribute("data-playing", "false");
  await page.keyboard.press("4");
  await expect(page.getByTestId("replay-speed-300")).toHaveAttribute("aria-checked", "true");
  await page.keyboard.press("Space");
  await expect(replay).toHaveAttribute("data-playing", "true");
  // Playing, the events of the record come as captions.
  await expect(page.getByTestId("caption")).toBeVisible({ timeout: 15_000 });
  await page.keyboard.press("Space");
  await expect(replay).toHaveAttribute("data-playing", "false");
  await page.keyboard.press("c");
  await expect(scene(page)).toHaveAttribute("data-camera", "seat");
  await page.keyboard.press("r");
  await expect(scene(page)).toHaveAttribute("data-rock", "drilled");
  await page.keyboard.press("f");
  await expect(app(page)).toHaveClass(/presenting/);
  await expect(page.locator("header.topbar")).toBeHidden();
  await page.keyboard.press("n");
  await expect(replay).toHaveAttribute("data-hole", "H002");
  await page.keyboard.press("?");
  await expect(page.getByTestId("key-help")).toContainText("배속 1×, 10×, 60×, 300×");
  const words = await replay.innerText();
  expect(INNER_WORDS.filter((word) => words.includes(word))).toEqual([]);
  // Leaving the screen leaves presentation mode.
  await page.getByTestId("replay-review").click();
  await expect(page.getByTestId("review")).toBeVisible();
  await expect(page.locator("header.topbar")).toBeVisible();
  expect(outside()).toEqual([]);
});
