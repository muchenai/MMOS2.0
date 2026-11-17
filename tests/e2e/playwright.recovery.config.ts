import { defineConfig } from "@playwright/test";
import documents from "./playwright.documents.config";

// Both suites intercept every API call; no application backend or business DB.
// The shared network guard must allow this config's own isolated Vite origin.
process.env.E2E_BASE_URL = "http://127.0.0.1:4197";
export default defineConfig({
  ...documents,
  testDir: ".",
  testMatch: ["document-specs/project-documents.spec.ts", "specs/directory-polling.spec.ts"],
  outputDir: "test-results/recovery",
});
