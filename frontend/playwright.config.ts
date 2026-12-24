import { defineConfig, devices } from "@playwright/test";

// The E2E test drives the real stack: Next.js (proxying /api) -> FastAPI -> Genie -> the real
// LLM from backend/.env. Postgres must be running. Replies take seconds, so timeouts are long.
export default defineConfig({
  testDir: "e2e",
  timeout: 300_000,
  expect: { timeout: 120_000 },
  retries: 0,
  workers: 1,
  use: { baseURL: "http://localhost:3000", trace: "retain-on-failure", ...devices["Desktop Chrome"] },
  webServer: [
    {
      command: "uv run uvicorn app.main:app --port 8000",
      cwd: "../backend",
      url: "http://127.0.0.1:8000/docs",
      reuseExistingServer: true,
      timeout: 60_000,
    },
    {
      command: "npm run dev",
      url: "http://localhost:3000/login",
      reuseExistingServer: true,
      timeout: 120_000,
    },
  ],
});
