import { defineConfig, devices } from '@playwright/test';
export default defineConfig({
  testDir: './project-specs', testMatch: ['output-entry-ui.spec.ts'], workers: 1,
  fullyParallel: false, retries: 0, timeout: 90_000, reporter: 'line',
  outputDir: 'test-results/output-entry',
  use: { baseURL: 'http://127.0.0.1:4203', trace: 'retain-on-failure' },
  webServer: { command: 'pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4203 --strictPort', cwd: '../..', url: 'http://127.0.0.1:4203/test/browser/output-entry.html', reuseExistingServer: false, timeout: 120_000 },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
