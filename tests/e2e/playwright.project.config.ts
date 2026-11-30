import { defineConfig, devices } from "@playwright/test";
import { readFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";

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
if (![frontendPort, backendPort].every((port) => Number.isInteger(port) && port > 1024 && port < 65536) || frontendPort === backendPort || [frontendPort, backendPort].some(port => [4175, 8080].includes(port))) {
  throw new Error("The isolated runner must supply distinct safe local ports.");
}
const frontendUrl = `http://127.0.0.1:${frontendPort}`;
const backendUrl = `http://127.0.0.1:${backendPort}`;
const revision = process.env.PROJECT_E2E_FLOW_REVISION ?? "1";
if (!["1", "7"].includes(revision)) throw new Error("PROJECT_E2E_FLOW_REVISION must be 1 or 7");
// Explicit-file opt-in keeps the existing default suites and ownership guards unchanged.
const contractsAcceptance = process.argv.some(argument => /(?:^|[/\\])contracts\.spec\.ts$/.test(argument));
const sevenBugsAcceptance = process.argv.some(argument => /(?:^|[/\\])seven-confirmed-bugs\.spec\.ts$/.test(argument));
if (sevenBugsAcceptance && revision !== "1") throw new Error("Seven-bug acceptance uses the revision 1 fixture partition");
const financeApprovalAcceptance = process.argv.some(argument => /(?:^|[/\\])finance-approvals\.spec\.ts$/.test(argument));
const financeCashAcceptance = process.argv.some(argument => /(?:^|[/\\])finance-cash\.spec\.ts$/.test(argument));
const operatingLive = process.argv.some(argument => /(?:^|[/\\])operating-live\.spec\.ts$/.test(argument));
if (operatingLive && revision !== "1") throw new Error("Operating live acceptance uses the revision 1 fixture partition");
const partition = process.env.PROJECT_E2E_BROWSER_PARTITION;
if (revision === "7" && partition) throw new Error("Revision 7 cannot reuse a historical policy partition");
if (partition) {
  const directory = dirname(resolve(process.env.PROJECT_E2E_FIXTURES!));
  const owner = JSON.parse(readFileSync(join(directory, "owner.json"), "utf8"));
  const permitted = process.env.PROJECT_E2E_MODE === "LEGACY" ? ["quotation-policy", "workflow", "remaining"] : ["quotation-policy", "routing", "remaining"];
  if (!permitted.includes(partition)
    || basename(process.env.PROJECT_E2E_FIXTURES!) !== "sessions.json"
    || basename(directory) !== process.env.POSTGRES_DB || owner.database !== process.env.POSTGRES_DB
    || owner.runner_pid !== Number(process.env.PROJECT_E2E_RUNNER_PID) || owner.browser_partition !== partition) {
    throw new Error("Browser partition requires this runner's exact owned database and fixture");
  }
}
const resultSuffix = `${process.env.PROJECT_E2E_MODE}${revision === "7" ? "-revision7" : ""}${partition ? `-${partition}` : ""}`;

export default defineConfig({
  testDir: "./project-specs",
  // Singleton approval policies live only in the routing partition owned by the runner.
  testMatch: sevenBugsAcceptance ? ["seven-confirmed-bugs.spec.ts"] : contractsAcceptance ? ["contracts.spec.ts"] : financeApprovalAcceptance ? ["finance-approvals.spec.ts"] : operatingLive ? ["operating-live.spec.ts"] : revision === "7" ? ["revision7-flow.spec.ts"] : partition === "quotation-policy" ? ["pmo-quotation-policy.spec.ts"] : partition === "routing" ? ["approval-routing.spec.ts"] : partition === "workflow" ? ["project-workflow.spec.ts"] : financeCashAcceptance ? ["finance-cash.spec.ts"] : process.env.PROJECT_E2E_MODE === "LEGACY"
    ? ["position-costs.spec.ts", "historical-project-import.spec.ts", "attendance-batch.spec.ts", "customer-delete.spec.ts", "pmo-initiation.spec.ts", "project-groups.spec.ts", "subproject-initiation.spec.ts", "monthly-attendance.spec.ts", "output-source.spec.ts", "output-collection.spec.ts", "output-attendance-workspace.spec.ts", "project-workflow.spec.ts", "project-detail-layout.spec.ts", "application-entry.spec.ts", "application-withdrawal.spec.ts", "requirement-unpublish.spec.ts", "requirement-sections.spec.ts", "trial-failure-review.spec.ts", "staged-settlement.spec.ts", "quotation-workflow.spec.ts", "invoice-confirmation-no-income.spec.ts"]
    : ["position-costs.spec.ts", "historical-project-import.spec.ts", "attendance-batch.spec.ts", "customer-delete.spec.ts", "pmo-initiation.spec.ts", "project-groups.spec.ts", "subproject-initiation.spec.ts", "monthly-attendance.spec.ts", "output-source.spec.ts", "output-collection.spec.ts", "output-attendance-workspace.spec.ts", "project-detail-layout.spec.ts", "application-entry.spec.ts", "application-withdrawal.spec.ts", "requirement-unpublish.spec.ts", "requirement-sections.spec.ts", "trial-failure-review.spec.ts", "pmo-todos.spec.ts", "permission-management.spec.ts", "granular-permissions.spec.ts", "retained-permissions.spec.ts", "quotation-workflow.spec.ts", "quotation-amendments.spec.ts", "acceptance-v2.spec.ts", "staged-settlement.spec.ts", "granular-settlement.spec.ts", "invoice-confirmation-no-income.spec.ts"],
  testIgnore: partition === "remaining" ? [process.env.PROJECT_E2E_MODE === "LEGACY" ? "**/project-workflow.spec.ts" : "**/approval-routing.spec.ts"] : [],
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [
    ["list"],
    ["html", { outputFolder: `playwright-report/project-${resultSuffix}`, open: "never" }],
  ],
  outputDir: `test-results/project-${resultSuffix}`,
  use: {
    baseURL: frontendUrl,
    channel: process.env.PROJECT_E2E_BROWSER_CHANNEL === "chrome" ? "chrome" : undefined,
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
