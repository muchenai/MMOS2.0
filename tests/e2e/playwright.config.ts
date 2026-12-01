import { defineConfig, devices } from "@playwright/test";

const frontendPort = process.env.SMOKE_FRONTEND_PORT ?? "4173";
const backendPort = process.env.SMOKE_BACKEND_PORT ?? "18080";
const frontendUrl = `http://127.0.0.1:${frontendPort}`;
const backendUrl = `http://127.0.0.1:${backendPort}`;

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
            `uv run python manage.py runserver 127.0.0.1:${backendPort} --noreload`,
          cwd: "../../apps/erp-server",
          url: `${backendUrl}/health/live`,
          reuseExistingServer: false,
          stdout: "pipe",
          timeout: 60_000,
        },
        {
          command:
            `pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port ${frontendPort} --strictPort`,
          url: frontendUrl,
          env: { ERP_API_PROXY: backendUrl },
          reuseExistingServer: false,
          timeout: 120_000,
        },
      ],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? frontendUrl,
    trace: "on-first-retry",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
