import { expect, type Locator, type Page, test as base } from "@playwright/test";
import path from "node:path";

/** A page whose console errors and failed requests fail the test. */
export const test = base.extend<{ problems: string[] }>({
  problems: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on("console", (message) => {
        if (message.type() === "error") problems.push(`console: ${message.text()}`);
      });
      page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));
      page.on("response", (response) => {
        if (response.status() >= 500) problems.push(`${response.status()} ${response.url()}`);
      });
      await use(problems);
      expect(problems, "the browser console has no errors").toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };

/** Save a picture below test-results/shots (CI uploads them; some go to docs/images). */
export async function shot(page: Page, name: string): Promise<void> {
  await page.screenshot({ path: path.join("test-results", "shots", `${name}.png`) });
}

/**
 * Colours of a picture taken of an element: "r,g,b" -> number of pixels, for the
 * colours that fill at least `least` pixels. The picture is decoded in the page.
 */
export async function shotColors(page: Page, locator: Locator, least = 12): Promise<Map<string, number>> {
  const png = (await locator.screenshot()).toString("base64");
  const found = await page.evaluate(
    async ([data, min]) => {
      const blob = await (await fetch(`data:image/png;base64,${data}`)).blob();
      const bitmap = await createImageBitmap(blob);
      const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
      const ctx = canvas.getContext("2d")!;
      ctx.drawImage(bitmap, 0, 0);
      const pixels = ctx.getImageData(0, 0, bitmap.width, bitmap.height).data;
      const counts = new Map<string, number>();
      for (let i = 0; i < pixels.length; i += 4) {
        const key = `${pixels[i]},${pixels[i + 1]},${pixels[i + 2]}`;
        counts.set(key, (counts.get(key) ?? 0) + 1);
      }
      return [...counts].filter(([, n]) => n >= (min as number));
    },
    [png, least] as const,
  );
  return new Map(found);
}

/** Pixels of a picture whose colour is within `tolerance` of the given one. */
export function pixelsNear(colors: Map<string, number>, rgb: [number, number, number], tolerance = 4): number {
  let total = 0;
  for (const [key, count] of colors) {
    const [r, g, b] = key.split(",").map(Number);
    if (Math.max(Math.abs(r! - rgb[0]), Math.abs(g! - rgb[1]), Math.abs(b! - rgb[2])) <= tolerance) {
      total += count;
    }
  }
  return total;
}

/**
 * Leave the drill screen and end its session, so that the server has room for the
 * sessions of the next tests. The record that ending makes is removed.
 */
export async function endDrill(page: Page): Promise<void> {
  const id = new URL(page.url()).pathname.match(/\/drill\/([0-9a-f]+)$/)?.[1];
  expect(id, "the page is a drill screen").toBeTruthy();
  await page.goto("about:blank");
  const done = await page.request.post(`/api/sessions/${id}/finish`);
  expect(done.ok()).toBe(true);
  const { run_id: runId } = (await done.json()) as { run_id: string };
  expect((await page.request.delete(`/api/runs/${encodeURIComponent(runId)}`)).ok()).toBe(true);
}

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
