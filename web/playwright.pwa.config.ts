import { defineConfig } from "@playwright/test";

// Checks the PRODUCTION build (service worker, manifest, offline shell, cold-start banner).
// The API URL points at a port where nothing listens, to simulate a sleeping backend.
export default defineConfig({
  testDir: "e2e",
  testMatch: "pwa.spec.ts",
  timeout: 120_000,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://localhost:4174",
    channel: "msedge",
    viewport: { width: 390, height: 844 },
  },
  webServer: {
    command: "npx vite build --outDir dist-pwa-test && npx vite preview --outDir dist-pwa-test --port 4174 --strictPort",
    url: "http://localhost:4174",
    reuseExistingServer: false,
    timeout: 120_000,
    env: { VITE_API_URL: "http://127.0.0.1:9" },
  },
});
