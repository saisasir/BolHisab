import { defineConfig, devices } from "@playwright/test";

// Runs against the production bundle served on http://127.0.0.1:4173.
// Preview-server build, startup, readiness, and teardown are owned by scripts/run-e2e.mjs.
// The API is mocked in these tests via route interception, so no backend is needed.
export default defineConfig({
  testDir: "./e2e",
  testIgnore: ["**/probe-buttons.spec.js"],
  timeout: 30000,
  fullyParallel: true,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:4173",
    trace: "off",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
