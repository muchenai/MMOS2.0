import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: "./project-specs", testMatch: "recruitment.spec.ts", workers: 1,
  retries: 0, timeout: 60000, reporter: "line", outputDir: "test-results/recruitment",
  use: { baseURL: "http://127.0.0.1:4197", trace: "retain-on-failure" },
  webServer: { command: "pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4197 --strictPort", cwd: "../..", url: "http://127.0.0.1:4197/test/browser/recruitment.html", reuseExistingServer: false, timeout: 120000 },
  projects: [{ name: "chromium-recruitment", use: { ...devices["Desktop Chrome"] } }],
});
