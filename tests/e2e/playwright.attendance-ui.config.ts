import { defineConfig, devices } from "@playwright/test";

// The mocked suite exercises the actual application entry, not a demo HTML page.
// Do not start Django or proxy unhandled requests to a developer's business server.
const origin = "http://127.0.0.1:4209";
export default defineConfig({
  testDir: "./specs",
  testMatch: "attendance-month.spec.ts",
  workers: 1,
  timeout: 60_000,
  reporter: "line",
  outputDir: "test-results/attendance-ui",
  use: { baseURL: origin, ...devices["Desktop Chrome"] },
  webServer: {
    command: "pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4209 --strictPort",
    cwd: "../..",
    url: origin,
    env: { ERP_API_PROXY: "http://127.0.0.1:1" },
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
