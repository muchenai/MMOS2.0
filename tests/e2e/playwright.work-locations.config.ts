import { defineConfig, devices } from '@playwright/test';
// Mocked HTTP only: no Django, business database, SSO, Feishu or TOS.
export default defineConfig({
  testDir: './project-specs', testMatch: ['work-locations.spec.ts'], workers: 1,
  fullyParallel: false, retries: 0, timeout: 60_000, reporter: 'line',
  outputDir: 'test-results/work-locations',
  use: { baseURL: 'http://127.0.0.1:4209', trace: 'retain-on-failure' },
  webServer: {
    command: 'pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4209 --strictPort',
    cwd: '../..', url: 'http://127.0.0.1:4209/test/browser/work-locations.html', reuseExistingServer: false, timeout: 120_000,
  },
  projects: [{ name: 'chromium-work-locations', use: { ...devices['Desktop Chrome'], channel: process.env.MMOS_TEST_BROWSER_CHANNEL || undefined } }],
});
