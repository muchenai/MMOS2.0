import { defineConfig, devices } from '@playwright/test';
// 使用现有Edge和合成HTTP响应，不调用飞书或真实业务接口。
export default defineConfig({
  testDir: './project-specs', testMatch: ['organization-foundation.spec.ts'], workers: 1,
  retries: 0, timeout: 60_000, reporter: 'line', outputDir: 'test-results/organization-foundation',
  use: { baseURL: 'http://127.0.0.1:4209', trace: 'retain-on-failure' },
  webServer: {
    command: 'pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4209 --strictPort',
    cwd: '../..', url: 'http://127.0.0.1:4209/test/browser/organization.html', reuseExistingServer: false, timeout: 120_000,
  },
  projects: [{ name: 'edge-organization', use: { ...devices['Desktop Chrome'], channel: process.env.MMOS_TEST_BROWSER_CHANNEL || 'msedge' } }],
});
