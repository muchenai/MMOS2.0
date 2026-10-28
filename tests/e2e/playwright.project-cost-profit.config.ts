import { defineConfig, devices } from '@playwright/test';

// Mocked HTTP only; no business database or real upstream requests.
export default defineConfig({
  testDir: './project-specs', testMatch: 'project-cost-profit.spec.ts', workers: 1,
  fullyParallel: false, retries: 0, timeout: 60_000, reporter: 'line',
  outputDir: 'test-results/project-cost-profit',
  use: { baseURL: 'http://127.0.0.1:4197', trace: 'retain-on-failure' },
  webServer: {
    command: 'pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4197 --strictPort',
    cwd: '../..', url: 'http://127.0.0.1:4197/test/browser/project-cost-profit.html',
    reuseExistingServer: false, timeout: 120_000,
  },
  projects: [{ name: 'chromium-project-cost', use: { ...devices['Desktop Chrome'] } }],
});
