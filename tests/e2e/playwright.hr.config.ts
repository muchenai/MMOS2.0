import { defineConfig, devices } from '@playwright/test';

const origin = process.env.HR_E2E_ORIGIN;
if (!origin || !/^http:\/\/127\.0\.0\.1:\d{4,5}$/.test(origin) || origin.endsWith(':4175') || !/^test_mmos_granular_[0-9a-f]{20}$/.test(process.env.HR_E2E_DATABASE ?? '') || !process.env.HR_E2E_FIXTURES || process.env.E2E_BASE_URL) throw new Error('Use the explicit Pytest-owned HR browser runner.');
export default defineConfig({
  testDir: './hr-specs', workers: 1, retries: 0, fullyParallel: false,
  reporter: [['list']], outputDir: 'test-results/hr',
  use: { baseURL: origin, trace: 'off', video: 'off' },
  projects: [{ name: 'chromium-hr', use: { ...devices['Desktop Chrome'] } }],
});
