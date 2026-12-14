import { defineConfig } from "@playwright/test";

// 127.0.0.1:8000 is the developer's own API and 5173 is Vite, so the test server has its own port.
const PORT = Number(process.env.E2E_PORT ?? 8765);
const ORIGIN = `http://127.0.0.1:${PORT}`;
const CI = Boolean(process.env.CI);

export default defineConfig({
  testDir: "./e2e",
  // The tests share one database, so they run one after the other.
  workers: 1,
  fullyParallel: false,
  forbidOnly: CI,
  retries: CI ? 1 : 0,
  reporter: CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  outputDir: "test-results",
  use: {
    baseURL: ORIGIN,
    // Set PLAYWRIGHT_CHANNEL=msedge to use an installed Edge instead of the downloaded Chromium.
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
    trace: "retain-on-failure",
  },
  webServer: {
    // The real API serving the built app (`npm run build` first) over a throwaway PostgreSQL.
    command: "uv run python -m tests.e2e.server",
    cwd: "..",
    url: `${ORIGIN}/api/v1/health`,
    env: { E2E_PORT: String(PORT) },
    reuseExistingServer: false,
    timeout: 180_000,
    stderr: "pipe",
  },
});
