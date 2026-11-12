import { defineConfig, devices } from '@playwright/test';
export default defineConfig({
  testDir: './project-specs', testMatch: ['invoice-workflow-ui.spec.ts', 'finance-company-confirmation.spec.ts'], workers: 1,
  fullyParallel: false, retries: 0, timeout: 60_000, reporter: 'line',
  outputDir: 'test-results/invoice-workflow',
  use: { baseURL: 'http://127.0.0.1:4199', trace: 'retain-on-failure' },
  webServer: { command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 4199 --strictPort', cwd: '../../apps/web-admin', url: 'http://127.0.0.1:4199/test/browser/invoice-workflow.html', reuseExistingServer: false, timeout: 120_000 },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], channel: 'chrome' } }],
});
