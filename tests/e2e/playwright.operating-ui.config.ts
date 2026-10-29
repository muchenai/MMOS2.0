import { defineConfig, devices } from "@playwright/test";

// Standalone, mocked HTTP UI suite. No backend, authentication fixture or database is started.
export default defineConfig({
  testDir: "./project-specs",
  testMatch: ["operating-workbench.spec.ts", "operating-calculation-detail.spec.ts"],
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  reporter: "line",
  outputDir: "test-results/operating-ui",
  use: { baseURL: "http://127.0.0.1:4194", trace: "retain-on-failure" },
  webServer: {
    command: "pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4194 --strictPort",
    cwd: "../..",
    url: "http://127.0.0.1:4194/test/browser/operating-workbench.html",
    reuseExistingServer: false,
    timeout: 120_000,
  },
  projects: [{ name: "chromium-operating-ui", use: { ...devices["Desktop Chrome"] } }],
});
