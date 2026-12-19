import { defineConfig } from "@playwright/test";
import { tmpdir } from "node:os";
import { join } from "node:path";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 40000,
  outputDir: join(tmpdir(), "alegia-playwright"),
  use: {
    baseURL: "http://127.0.0.1:5173",
    channel: process.env.ALEGIA_BROWSER || "chrome",
    locale: "es-PE", timezoneId: "America/Lima", contextOptions: { reducedMotion: "reduce" },
  },
  webServer: [
    { command: "python -B backend/tests/harness_e2e.py", url: "http://127.0.0.1:8002/__escenario/agenda", timeout: 60000 },
    { command: "node e2e/servidor.mjs", url: "http://127.0.0.1:5173", timeout: 60000 },
  ],
});
