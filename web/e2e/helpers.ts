import { expect, type Page, test as base } from "@playwright/test";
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
