import { defineConfig } from "vitest/config";

// The development server hands /api (and its websockets) to the backend:
//   mwd-sim serve --port 8000     and     npm run dev
const backend = process.env.MWD_SIM_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  server: {
    proxy: { "/api": { target: backend, ws: true } },
  },
  build: { outDir: "dist", chunkSizeWarningLimit: 1500 },
  test: { include: ["src/**/*.test.ts"], environment: "node" },
});
