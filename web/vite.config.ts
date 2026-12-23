import { execSync } from "node:child_process";
import { readFileSync } from "node:fs";

import { defineConfig } from "vitest/config";

// The development server hands /api (and its websockets) to the backend:
//   mwd-sim serve --port 8000     and     npm run dev
const backend = process.env.MWD_SIM_API ?? "http://127.0.0.1:8000";

// What the screen shows as its build: the version of web/package.json and the commit
// it was built from (MWD_SIM_COMMIT where there is no git checkout; empty if unknown).
function commit(): string {
  if (process.env.MWD_SIM_COMMIT) return process.env.MWD_SIM_COMMIT;
  try {
    return execSync("git rev-parse --short HEAD", { stdio: ["ignore", "pipe", "ignore"] })
      .toString()
      .trim();
  } catch {
    return "";
  }
}
const pkg = JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf-8")) as {
  version: string;
};

export default defineConfig({
  define: { __BUILD__: JSON.stringify({ version: pkg.version, commit: commit() }) },
  server: {
    proxy: { "/api": { target: backend, ws: true } },
  },
  build: { outDir: "dist", chunkSizeWarningLimit: 1500 },
  test: { include: ["src/**/*.test.ts"], environment: "node" },
});
