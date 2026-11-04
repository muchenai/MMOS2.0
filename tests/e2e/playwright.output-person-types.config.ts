import { defineConfig, devices } from '@playwright/test';

// Standalone HTTP mocks only: no Django, authentication fixture, database or source system.
export default defineConfig({
  testDir: './project-specs', testMatch: ['output-person-types-ui.spec.ts'], workers: 1,
  fullyParallel: false, retries: 0, timeout: 60_000, reporter: 'line',
  outputDir: 'test-results/output-person-types',
  use: { baseURL: 'http://127.0.0.1:4198', trace: 'retain-on-failure' },
  webServer: {
    command: 'pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4198 --strictPort',
    cwd: '../..', url: 'http://127.0.0.1:4198/test/browser/output-person-types.html', reuseExistingServer: false, timeout: 120_000,
  },
  projects: [{ name: 'chromium-output-person-types', use: { ...devices['Desktop Chrome'] } }],
});
