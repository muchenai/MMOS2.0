import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./specs",
  fullyParallel: true,
  retries: process.env.CI ? 2 : 0,
  reporter: [
    ["html", { outputFolder: "playwright-report/smoke", open: "never" }],
  ],
  outputDir: "test-results/smoke",
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : [
        {
          command:
            "uv run python manage.py runserver 127.0.0.1:18080 --noreload",
          cwd: "../../apps/erp-server",
          url: "http://127.0.0.1:18080/health/live",
          reuseExistingServer: false,
          stdout: "pipe",
          timeout: 60_000,
        },
        {
          command:
            "pnpm --filter @enterprise-erp/web-admin dev --host 127.0.0.1 --port 4173 --strictPort",
          url: "http://127.0.0.1:4173",
          env: { ERP_API_PROXY: "http://127.0.0.1:18080" },
          reuseExistingServer: false,
          timeout: 120_000,
        },
      ],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:4173",
    trace: "on-first-retry",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
