import { defineConfig, devices } from '@playwright/test';

// Deliberately independent of the authenticated smoke/live-backend configuration.
// reuseExistingServer:false fails closed if this port is already occupied.
export default defineConfig({
  testDir: './specs',
  testMatch: 'person-identity-linking.spec.ts',
  workers: 1,
  retries: 0,
  reporter: [['list']],
  outputDir: '../../scratch/person-linking-acceptance',
  webServer: {
    command: 'pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4291 --strictPort',
    cwd: '../..',
    url: 'http://127.0.0.1:4291',
    env: { ERP_API_PROXY: 'http://127.0.0.1:1' },
    reuseExistingServer: false,
    timeout: 120_000,
  },
  use: { baseURL: 'http://127.0.0.1:4291', storageState: undefined, serviceWorkers: 'block', trace: 'off' },
  projects: [{ name: 'synthetic-chromium', use: { ...devices['Desktop Chrome'] } }],
});
