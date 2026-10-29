import { defineConfig, devices } from "@playwright/test";

// Mocked HTTP only; no Django server, business database, SSO or upstream feed.
export default defineConfig({
  testDir: "./project-specs", testMatch: ["company-calendar.spec.ts", "operating-source-reuse.spec.ts"], workers: 1,
  fullyParallel: false, retries: 0, timeout: 60_000, reporter: "line",
  outputDir: "test-results/company-calendar",
  use: { baseURL: "http://127.0.0.1:4196", trace: "retain-on-failure" },
  webServer: {
    command: "pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4196 --strictPort",
    cwd: "../..", url: "http://127.0.0.1:4196/test/browser/company-calendar.html",
    reuseExistingServer: false, timeout: 120_000,
  },
  projects: [{ name: "chromium-company-calendar", use: { ...devices["Desktop Chrome"] } }],
});
