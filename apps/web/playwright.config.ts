import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e", workers: 1, timeout: 90000,
  testIgnore: "mvp.spec.ts",
  use: { baseURL: "http://localhost:3011", permissions: ["camera", "microphone"],
    launchOptions: { args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--auto-select-desktop-capture-source=Entire screen"] } },
  webServer: [
    { command: "node e2e/harness-server.mjs api", cwd: __dirname, url: "http://127.0.0.1:8011/api/v1/health/live", reuseExistingServer: false, gracefulShutdown: { signal: "SIGTERM", timeout: 5000 },
      env: { LIVEKIT_URL: "ws://127.0.0.1:7880", LIVEKIT_API_KEY: "devkey", LIVEKIT_API_SECRET: "secret", AGENT_ENABLED: "false", CORS_ORIGINS: "http://localhost:3011" } },
    // Invoke Next directly so Windows does not leave an npm.cmd wrapper alive
    // during Playwright's webServer teardown.
    { command: "node e2e/harness-server.mjs web", cwd: __dirname, url: "http://localhost:3011/login", reuseExistingServer: false, gracefulShutdown: { signal: "SIGTERM", timeout: 5000 }, env: { NEXT_PUBLIC_API_URL: "http://localhost:8011", TELLSMITH_E2E: "1" } },
  ],
});
