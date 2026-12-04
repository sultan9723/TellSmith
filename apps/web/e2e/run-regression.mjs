import { spawn } from "node:child_process";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const root = path.resolve(fileURLToPath(new URL("..", import.meta.url)));
const script = path.join(root, "e2e", "harness-server.mjs");
const owned = [];
const harnessEnv = {
  TELLSMITH_TEST_HARNESS: "1",
  LIVEKIT_URL: "ws://127.0.0.1:7880",
  LIVEKIT_API_KEY: "devkey",
  LIVEKIT_API_SECRET: "secret",
  AGENT_ENABLED: "false",
  CORS_ORIGINS: "http://localhost:3011",
};

function start(mode, extra = {}) {
  const child = spawn(process.execPath, [script, mode], {
    cwd: root,
    env: { ...process.env, ...harnessEnv, ...extra },
    stdio: "inherit",
    windowsHide: true,
  });
  owned.push(child);
  return child;
}

function stop() {
  for (const child of owned) {
    if (child.pid && !child.killed) {
      spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], {
        stdio: "ignore",
        windowsHide: true,
      });
    }
  }
}

async function waitFor(url) {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {}
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

let code = 1;
try {
  start("api");
  start("web", { NEXT_PUBLIC_API_URL: "http://localhost:8011", TELLSMITH_E2E: "1" });
  await waitFor("http://127.0.0.1:8011/api/v1/health/live");
  await waitFor("http://localhost:3011/login");
  const npm = process.platform === "win32" ? "npm.cmd" : "npm";
  const test = spawn(npm, ["run", "e2e", "--", "--config=playwright.regression.config.ts"], {
    cwd: root,
    env: { ...process.env, NEXT_PUBLIC_API_URL: "http://localhost:8011", TELLSMITH_E2E: "1" },
    stdio: "inherit",
    windowsHide: true,
    // Node 24 refuses to spawn .cmd files without a shell on Windows (EINVAL).
    shell: process.platform === "win32",
  });
  code = await new Promise((resolve) => test.once("exit", (value) => resolve(value ?? 1)));
} finally {
  stop();
}
process.exit(code);
