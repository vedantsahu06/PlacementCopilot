import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.E2E_PORT ?? 8765);

/**
 * End-to-end tests against the real FastAPI app serving the built web app.
 *
 * The server runs isolated from any developer secrets: in-memory storage, required
 * auth, no Gemini, no live job search, and lexical retrieval. Build the web app first
 * (`npm run build`); the backend serves web/dist.
 */
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `uv run uvicorn app.main:app --host 127.0.0.1 --port ${PORT}`,
    cwd: "..",
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: {
      ENVIRONMENT: "development",
      STORAGE_MODE: "memory",
      MONGODB_URI: "",
      AUTH_MODE: "required",
      JWT_SECRET: "e2e-only-secret-not-used-anywhere-else-0123456789",
      GEMINI_API_KEY: "",
      GOOGLE_API_KEY: "",
      JSEARCH_API_KEY: "",
      RETRIEVAL_MODE: "lexical",
      LOG_LEVEL: "WARNING",
    },
  },
});
