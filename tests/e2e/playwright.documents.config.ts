import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./document-specs", workers: 1, retries: 0,
  use: { baseURL: "http://127.0.0.1:4197", trace: "off" },
  webServer: { command: "pnpm --filter @mmos/web-admin dev --host 127.0.0.1 --port 4197 --strictPort", cwd: "../..", url: "http://127.0.0.1:4197", reuseExistingServer: false },
});
