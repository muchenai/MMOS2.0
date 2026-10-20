import { defineConfig, devices } from "@playwright/test";

// Explicit opt-in suite; never start or exercise the ordinary backend E2E server.
export default defineConfig({
  testDir: "./preview-specs",
  fullyParallel: true,
  retries: 0,
  reporter: "line",
  outputDir: "test-results/visual-preview",
  use: { baseURL: "http://127.0.0.1:4186", trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
