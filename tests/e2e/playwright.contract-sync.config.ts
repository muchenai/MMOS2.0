import { defineConfig } from '@playwright/test';
import preview from './playwright.visual-preview.config';

export default defineConfig({
  ...preview,
  testMatch: ['contracts-layout.spec.ts'],
  workers: 1,
  use: { ...preview.use, baseURL: 'http://127.0.0.1:4199' },
  webServer: {
    command: 'pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4199 --strictPort',
    cwd: '../..', url: 'http://127.0.0.1:4199', reuseExistingServer: false, timeout: 120_000,
  },
});
