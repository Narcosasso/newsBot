// Test smoke dell'interfaccia: l'app vera (tests/e2e_server.py) con catalogo finto, su telefono e su desktop.
// Prima: npm run build. Poi: npm run test:e2e
import { existsSync } from "node:fs";
import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.E2E_PORT ?? 8765);
// Il server parte dalla radice del repo (cwd ".."): il percorso del venv è relativo a lì.
const python = process.env.E2E_PYTHON ?? (existsSync("../.venv/bin/python") ? ".venv/bin/python" : "python3");

export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "list" : [["list"], ["html", { open: "never" }]],
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "off", locale: "it-IT", timezoneId: "Europe/Rome" },
  projects: [
    { name: "mobile", use: { ...devices["iPhone 13"], browserName: "chromium" } },
    { name: "desktop", use: { browserName: "chromium", viewport: { width: 1366, height: 860 } } },
  ],
  webServer: {
    command: `${python} -m tests.e2e_server`,
    cwd: "..",
    url: `http://127.0.0.1:${PORT}/health`,
    env: { E2E_PORT: String(PORT) },
    reuseExistingServer: !process.env.CI,
    timeout: 30_000,
  },
});
