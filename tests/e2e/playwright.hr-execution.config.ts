import { defineConfig, devices } from '@playwright/test';

const origin = process.env.HR_E2E_ORIGIN;
if (!origin || !/^http:\/\/127\.0\.0\.1:\d{4,5}$/.test(origin) || origin.endsWith(':4175') || !/^test_mmos_granular_[0-9a-f]{20}$/.test(process.env.HR_E2E_DATABASE ?? '') || !process.env.HR_E2E_FIXTURES || process.env.HR_EXECUTION_BROWSER_E2E !== '1' || !['configure', 'waiting', 'applied'].includes(process.env.HR_EXECUTION_E2E_PHASE ?? '') || process.env.E2E_BASE_URL) throw new Error('Use the explicit Pytest-owned HR execution browser runner.');
export default defineConfig({
  testDir: './hr-execution-specs', workers: 1, retries: 0, fullyParallel: false,
  reporter: [['list']], outputDir: 'test-results/hr-execution', timeout: 60_000,
  use: { baseURL: origin, actionTimeout: 15_000, trace: 'off', video: 'off', screenshot: 'off' },
  projects: [{ name: 'chromium-hr-execution', use: { ...devices['Desktop Chrome'] } }],
});
