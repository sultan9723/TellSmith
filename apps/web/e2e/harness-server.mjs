import { spawn } from "node:child_process";
import process from "node:process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const mode = process.argv[2];
const root = path.resolve(fileURLToPath(new URL(".", import.meta.url)), "..", "..", "..");
const commands = {
  api: { file: "python", args: ["-m", "uvicorn", "evaluation.mvp_browser:app", "--host", "127.0.0.1", "--port", "8011"], cwd: path.join(root, "services", "api") },
  web: { file: "node", args: ["node_modules/next/dist/bin/next", "dev", "--port", "3011"], cwd: path.join(root, "apps", "web") },
};
if (!commands[mode]) throw new Error(`Unknown TellSmith harness server: ${mode}`);

const child = spawn(commands[mode].file, commands[mode].args, { cwd: commands[mode].cwd, env: process.env, stdio: "inherit", windowsHide: true });
let stopping = false;
const parentPid = process.ppid;
function stop() {
  if (stopping) return;
  stopping = true;
  if (process.platform === "win32") {
    spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore", windowsHide: true }).once("close", () => process.exit(0));
  } else {
    child.kill("SIGTERM");
    setTimeout(() => process.exit(0), 1000).unref();
  }
}
process.once("SIGINT", stop);
process.once("SIGTERM", stop);
// The runner owns this child process and performs teardown in its finally
// block. Do not treat inherited stdin closing (common in CI/non-interactive
// PowerShell) as a server shutdown signal; it can happen before readiness.
process.stdin.resume();
// Playwright launches webServer commands through cmd.exe on Windows. If the
// shell exits without forwarding its signal, reap the owned child when the
// parent disappears so the runner cannot hang during teardown.
const parentWatch = setInterval(() => {
  try { process.kill(parentPid, 0); } catch { clearInterval(parentWatch); stop(); }
}, 250);
child.once("exit", (code, signal) => {
  if (!stopping) process.exit(code ?? (signal ? 1 : 0));
});
