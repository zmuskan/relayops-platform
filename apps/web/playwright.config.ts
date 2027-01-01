import { defineConfig, devices } from "@playwright/test";

// Other ports let two copies of the repository, each with its own test database, run at once.
const API_PORT = process.env.E2E_API_PORT ?? "8010";
const WEB_PORT = process.env.E2E_WEB_PORT ?? "5180";
const WEB = `http://localhost:${WEB_PORT}`;

// The built application, in front of the real API and the test database, which the API server
// rebuilds when it starts. So each run begins with the same records, and there are no retries.
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  workers: 2,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: WEB,
    locale: "en-IN",
    timezoneId: "America/New_York", // the screens must show Indian time anyway
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `uv run python -m tests.end_to_end.server --port ${API_PORT}`,
      cwd: "../..",
      url: `http://127.0.0.1:${API_PORT}/system`,
      timeout: 120_000,
      reuseExistingServer: false,
    },
    {
      command: `npm run build && npm run preview -- --port ${WEB_PORT}`,
      url: WEB,
      env: { RELAYOPS_API_URL: `http://127.0.0.1:${API_PORT}` },
      timeout: 120_000,
      reuseExistingServer: false,
    },
  ],
});
