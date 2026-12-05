import { defineConfig } from "@playwright/test";

// E2E: starts the backend with LLM_MODE=fake (no Gemini quota; Supabase is real) on :8001
// and the Vite dev server on :5174, then drives a phone-sized Microsoft Edge window.
const API = "http://127.0.0.1:8001";
const WEB = "http://localhost:5174";

export default defineConfig({
  testDir: "e2e",
  testIgnore: "pwa.spec.ts", // runs against the production build: npm run test:pwa
  timeout: 240_000,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: WEB,
    channel: "msedge", // uses the installed Edge; run `npx playwright install chromium` and remove this line to use Chromium
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2, // crisp phone screenshots
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "..\\backend\\venv\\Scripts\\python.exe -m uvicorn app.main:app --port 8001",
      cwd: "../backend",
      url: `${API}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        LLM_MODE: "fake",
        FAKE_DELAY_S: "1",
        CORS_ORIGINS: "http://localhost:5174,http://127.0.0.1:5174",
      },
    },
    {
      command: "npm run dev -- --port 5174 --strictPort",
      url: WEB,
      reuseExistingServer: false,
      timeout: 60_000,
      env: { VITE_API_URL: API },
    },
  ],
});
