import { defineConfig, devices } from '@playwright/test';
const origin = process.env.MMOS_CLI_E2E_ORIGIN;
if (!origin || !/^http:\/\/127\.0\.0\.1:\d{4,5}$/.test(origin) || origin.endsWith(':4175') ||
    !/^test_mmos_granular_[0-9a-f]{20}$/.test(process.env.MMOS_CLI_E2E_DATABASE ?? '') ||
    !process.env.MMOS_CLI_E2E_FIXTURES || !process.env.MMOS_CLI_HOME || process.env.E2E_BASE_URL) {
  throw new Error('Use the explicit Pytest-owned CLI browser runner.');
}
export default defineConfig({
  testDir: './cli-specs', workers: 1, retries: 0, fullyParallel: false, timeout: 120_000,
  reporter: [['list']], outputDir: 'test-results/cli',
  use: { baseURL: origin, trace: 'off', video: 'off' },
  projects: [{ name: 'chromium-cli', use: { ...devices['Desktop Chrome'] } }],
});
