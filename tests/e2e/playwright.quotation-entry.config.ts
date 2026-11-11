import { defineConfig, devices } from '@playwright/test';
export default defineConfig({
  testDir: './project-specs', testMatch: ['quotation-entry-ui.spec.ts'], workers: 1,
  retries: 0, timeout: 60_000, reporter: 'line', outputDir: 'test-results/quotation-entry',
  use: { baseURL: 'http://127.0.0.1:4201', trace: 'retain-on-failure' },
  webServer: { command: 'pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4201 --strictPort', cwd: '../..', url: 'http://127.0.0.1:4201/src/test/browser/quotation-entry.html', reuseExistingServer: false, timeout: 120_000 },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
