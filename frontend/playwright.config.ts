import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests",
  testMatch: "**/*.spec.ts",
  timeout: 240_000,
  workers: 1,
  use: {
    baseURL: process.env.CORANTO_E2E_BASE_URL ?? "http://localhost:8080",
    colorScheme: "light",
    viewport: { width: 1440, height: 900 },
  },
});
