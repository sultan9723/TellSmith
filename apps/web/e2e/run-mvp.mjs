import { spawn } from "node:child_process";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const root = path.resolve(fileURLToPath(new URL("..", import.meta.url)));
const script = path.join(root, "e2e", "harness-server.mjs");
const owned = [];
const start = (mode, env) => {
  const child = spawn(process.execPath, [script, mode], { cwd: root, env: { ...process.env, ...env }, stdio: "inherit", windowsHide: true });
  owned.push(child);
  return child;
};
const stop = () => owned.forEach((child) => child.pid && spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore", windowsHide: true }));
const waitFor = async (url) => {
  for (let i = 0; i < 120; i += 1) {
    try { if ((await fetch(url)).ok) return; } catch {}
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`Timed out waiting for ${url}`);
};
let code = 1;
try {
  start("api", { TELLSMITH_TEST_HARNESS: "1", LIVEKIT_URL: "ws://127.0.0.1:7880", LIVEKIT_API_KEY: "devkey", LIVEKIT_API_SECRET: "secret", AGENT_ENABLED: "false", CORS_ORIGINS: "http://localhost:3011" });
  start("web", { NEXT_PUBLIC_API_URL: "http://localhost:8011", TELLSMITH_E2E: "1" });
  await waitFor("http://127.0.0.1:8011/api/v1/health/live");
  await waitFor("http://localhost:3011/login");
  const test = spawn(process.execPath, [path.join(root, "node_modules", "@playwright", "test", "cli.js"), "test", "--config", "playwright.mvp.config.ts", ...process.argv.slice(2)], { cwd: root, stdio: "inherit", windowsHide: true });
  code = await new Promise((resolve) => test.once("exit", (value) => resolve(value ?? 1)));
} finally { stop(); }
process.exit(code);
