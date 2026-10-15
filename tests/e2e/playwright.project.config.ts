import { defineConfig, devices } from "@playwright/test";

const port = process.env.PROJECT_E2E_WEB_PORT ?? "4175";
if (!/^\d{4,5}$/.test(port) || Number(port) < 1024 || Number(port) > 65535) throw new Error("PROJECT_E2E_WEB_PORT must be a valid local port");
const origin = `http://127.0.0.1:${port}`;

if (
  process.env.E2E_BASE_URL ||
  !process.env.PROJECT_E2E_FIXTURES ||
  !["LEGACY", "GRANULAR"].includes(process.env.PROJECT_E2E_MODE ?? "") ||
  !/^erp_e2e_[0-9a-f]{32}$/.test(process.env.POSTGRES_DB ?? "")
) {
  throw new Error(
    "Use pnpm test:e2e:project; this suite requires the isolated local runner.",
  );
}

const frontendPort = Number(process.env.PROJECT_E2E_FRONTEND_PORT);
const backendPort = Number(process.env.PROJECT_E2E_BACKEND_PORT);
if (![frontendPort, backendPort].every((port) => Number.isInteger(port) && port > 1024 && port < 65536) || frontendPort === backendPort || [frontendPort, backendPort].includes(4175)) {
  throw new Error("The isolated runner must supply distinct safe local ports.");
}
const frontendUrl = `http://127.0.0.1:${frontendPort}`;
const backendUrl = `http://127.0.0.1:${backendPort}`;

export default defineConfig({
  testDir: "./project-specs",
  testMatch: process.env.PROJECT_E2E_MODE === "LEGACY"
    ? ["subproject-initiation.spec.ts", "monthly-attendance.spec.ts", "output-source.spec.ts", "output-collection.spec.ts", "project-workflow.spec.ts", "project-detail-layout.spec.ts", "application-entry.spec.ts", "application-withdrawal.spec.ts", "requirement-unpublish.spec.ts", "requirement-sections.spec.ts", "trial-failure-review.spec.ts", "staged-settlement.spec.ts", "quotation-workflow.spec.ts"]
    : ["subproject-initiation.spec.ts", "monthly-attendance.spec.ts", "output-source.spec.ts", "output-collection.spec.ts", "project-detail-layout.spec.ts", "application-entry.spec.ts", "application-withdrawal.spec.ts", "requirement-unpublish.spec.ts", "requirement-sections.spec.ts", "trial-failure-review.spec.ts", "pmo-todos.spec.ts", "permission-management.spec.ts", "granular-permissions.spec.ts", "retained-permissions.spec.ts", "quotation-workflow.spec.ts", "acceptance-v2.spec.ts", "staged-settlement.spec.ts", "granular-settlement.spec.ts"],
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [
    ["list"],
    ["html", { outputFolder: `playwright-report/project-${process.env.PROJECT_E2E_MODE}`, open: "never" }],
  ],
  outputDir: `test-results/project-${process.env.PROJECT_E2E_MODE}`,
  use: {
    baseURL: frontendUrl,
    trace: "off", // Session credentials must never enter trace/network artifacts.
    video: "off",
  },
  webServer: [
    {
      command: `uv run python manage.py runserver 127.0.0.1:${backendPort} --noreload`,
      cwd: "../../apps/erp-server",
      url: `${backendUrl}/health/live`,
      reuseExistingServer: false,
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
  projects: [
    { name: "chromium-project", use: { ...devices["Desktop Chrome"] } },
  ],
});
