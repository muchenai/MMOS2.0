import { defineConfig, devices } from '@playwright/test';
export default defineConfig({
  testDir: './project-specs', testMatch: ['reminder-center-ui.spec.ts'], workers: 1,
  fullyParallel: false, retries: 0, timeout: 60_000, reporter: 'line',
  outputDir: 'test-results/reminder-center',
  use: { baseURL: 'http://127.0.0.1:4199', trace: 'retain-on-failure' },
  webServer: { command: 'pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4199 --strictPort', cwd: '../..', url: 'http://127.0.0.1:4199/test/browser/reminder-center.html', reuseExistingServer: false, timeout: 120_000 },
  projects: [{ name: 'chromium-reminder-center', use: { ...devices['Desktop Chrome'] } }],
});
