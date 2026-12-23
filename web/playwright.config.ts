import { defineConfig } from "@playwright/test";

// The tests run against the built UI (npm run build) served by the Python server
// with a workspace of simulator output (e2e/serve.py).
//
// Browser: the Chromium that Playwright installs (CI: npx playwright install
// --with-deps chromium). PW_CHANNEL=chrome uses an installed Chrome instead, and
// PW_CHROMIUM_PATH a given binary. WebGL runs on the software renderer.
const port = Number(process.env.E2E_PORT ?? 8377);
const channel = process.env.PW_CHANNEL || undefined;
const executablePath = process.env.PW_CHROMIUM_PATH || undefined;
// PW_SCALE=2 makes the pictures of e2e/shots sharp enough for the documents.
const deviceScaleFactor = Number(process.env.PW_SCALE ?? 1);

// WebGL on the software renderer.
const GL = ["--enable-unsafe-swiftshader", "--use-gl=angle", "--use-angle=swiftshader"];

export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    channel,
    launchOptions: {
      executablePath,
      args: GL,
    },
    screenshot: "only-on-failure",
    trace: "off",
  },
  projects: [
    { name: "chromium", testIgnore: /scale\.spec\.ts$/ },
    {
      // A display scale of 125% and scrollbars that take room (e2e/scale.spec.ts).
      name: "scale",
      testMatch: /scale\.spec\.ts$/,
      use: {
        deviceScaleFactor: 1.25,
        viewport: { width: 1990, height: 1001 },
        launchOptions: {
          executablePath,
          args: [...GL, "--force-device-scale-factor=1.25"],
          ignoreDefaultArgs: ["--hide-scrollbars"],
        },
      },
    },
  ],
  webServer: {
    command: `python e2e/serve.py --port ${port}`,
    url: `http://127.0.0.1:${port}/api/meta`,
    timeout: 180_000,
    reuseExistingServer: !process.env.CI,
    stdout: "pipe",
  },
});
