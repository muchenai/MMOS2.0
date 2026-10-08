import { defineConfig, devices } from "@playwright/test";

const port = process.env.PROJECT_E2E_WEB_PORT ?? "4175";
if (!/^\d{4,5}$/.test(port) || Number(port) < 1024 || Number(port) > 65535) throw new Error("PROJECT_E2E_WEB_PORT must be a valid local port");
const origin = `http://127.0.0.1:${port}`;

if (
  process.env.E2E_BASE_URL ||
  !process.env.PROJECT_E2E_FIXTURES ||
  !/^erp_e2e_[0-9a-f]{32}$/.test(process.env.POSTGRES_DB ?? "")
) {
  throw new Error(
    "Use pnpm test:e2e:project; this suite requires the isolated local runner.",
  );
}

export default defineConfig({
  testDir: "./project-specs",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [
    ["list"],
    ["html", { outputFolder: "playwright-report/project", open: "never" }],
  ],
  outputDir: "test-results/project",
  use: {
    baseURL: origin,
    trace: "off", // Session credentials must never enter trace/network artifacts.
    video: "off",
  },
  webServer: [
    {
      command: "uv run python manage.py runserver 127.0.0.1:18082 --noreload",
      cwd: "../../apps/erp-server",
      url: "http://127.0.0.1:18082/health/live",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command:
        `pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port ${port} --strictPort`,
      url: origin,
      env: { ERP_API_PROXY: "http://127.0.0.1:18082" },
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
  projects: [
    { name: "chromium-project", use: { ...devices["Desktop Chrome"] } },
  ],
});
