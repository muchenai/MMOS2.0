import { defineConfig, devices } from '@playwright/test';
export default defineConfig({
  testDir: './project-specs', testMatch: ['banking-ui.spec.ts'], workers: 1,
  fullyParallel: false, retries: 0, timeout: 60_000, reporter: 'line',
  outputDir: 'test-results/banking',
  use: { baseURL: 'http://127.0.0.1:4198', trace: 'retain-on-failure' },
  webServer: { command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 4198 --strictPort', cwd: '../../apps/web-admin', url: 'http://127.0.0.1:4198/test/browser/banking.html', reuseExistingServer: false, timeout: 120_000 },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], channel: 'chrome' } }],
});
