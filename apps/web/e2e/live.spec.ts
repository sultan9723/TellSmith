import { test, expect, BrowserContext } from "@playwright/test";
import { randomUUID } from "node:crypto";

const api = "http://localhost:8011/api/v1";
async function post(context: BrowserContext, route: string, data?: unknown) {
  const csrf = await context.request.get(`${api}/auth/csrf`);
  const response = await context.request.post(api + route, { data, headers: { Origin: "http://localhost:3011", "X-CSRF-Token": (await csrf.json()).csrf_token } });
  expect(response.ok(), await response.text()).toBeTruthy();
  return response.status() === 204 ? null : response.json();
}
async function account(context: BrowserContext) {
  const email = `browser-${randomUUID()}@example.com`;
  const result = await context.request.post(`${api}/auth/register`, { data: { email, password: "browser-test-passphrase-123" } });
  expect(result.status()).toBe(201); return email;
}

test("two authorized people exchange media, rejoin, and end a real room", async ({ browser }) => {
  // Synthetic device tracks, real users/LiveKit/WebRTC: no mocked participants or media server.
  const a = await browser.newContext({ permissions: ["camera", "microphone"] });
  const b = await browser.newContext({ permissions: ["camera", "microphone"] });
  await account(a); const email = await account(b);
  const org = await post(a, "/organizations", { name: "Browser team", slug: `browser-${randomUUID()}` });
  await post(a, `/organizations/${org.id}/members`, { email, role: "client" });
  const project = await post(a, `/organizations/${org.id}/projects`, { name: "Media evidence", slug: "media-evidence" });
  const session = await post(a, `/projects/${project.id}/live-sessions`);
  const route = `http://localhost:3011/workspace/live/${project.id}?session=${session.id}`;
  const c = await browser.newContext();
  await account(c);
  const denied = await c.newPage();
  await denied.goto(route);
  await expect(denied.locator("p[role=alert]")).toBeVisible();
  await expect(denied.getByRole("button", { name: "Join meeting", exact: true })).toHaveCount(0);
  await c.close();
  const one = await a.newPage(); const two = await b.newPage();
  await one.goto(route); await two.goto(route);
  await one.getByRole("button", { name: "Join meeting", exact: true }).click();
  await two.getByRole("button", { name: "Join meeting", exact: true }).click();
  await expect(one.getByTestId("participants").locator("li")).toHaveCount(2, { timeout: 30000 });
  await expect(two.getByTestId("participants").locator("li")).toHaveCount(2);
  await one.getByRole("button", { name: "Enable microphone" }).click();
  await one.getByRole("button", { name: "Enable camera" }).click();
  await expect(two.locator("video")).toHaveCount(1, { timeout: 15000 });
  await expect.poll(() => two.locator("video").evaluate((el: HTMLVideoElement) => el.readyState)).toBeGreaterThan(1);
  await expect.poll(() => two.locator("audio").count()).toBeGreaterThan(0);
  await expect.poll(() => two.locator("audio").first().evaluate((el: HTMLAudioElement) => el.readyState)).toBeGreaterThan(1);
  await one.getByRole("button", { name: "Share screen", exact: true }).click();
  await expect(two.locator("video")).toHaveCount(2, { timeout: 15000 });
  await one.getByRole("button", { name: "Stop sharing" }).click();
  await expect(two.locator("video")).toHaveCount(1);
  // A leave/rejoin is a real reconnect path: the browser obtains a fresh token and
  // reconnects to the same durable room, rather than simulating a participant.
  await expect(two.getByTestId("connection")).toHaveText("connected", { timeout: 30000 });
  await expect(one.getByRole("button", { name: "Mute microphone" })).toBeVisible();
  // The harness runs with AGENT_ENABLED=false, so the redesigned screen hides the voice panel.
  await expect(one.locator('aside[aria-label="Voice assistant"]')).toHaveCount(0);
  await two.getByRole("button", { name: "Leave meeting" }).click();
  await expect(one.getByTestId("participants").locator("li")).toHaveCount(1, { timeout: 15000 });
  await two.getByRole("button", { name: "Join meeting", exact: true }).click();
  await expect(one.getByTestId("participants").locator("li")).toHaveCount(2, { timeout: 15000 });
  await one.getByRole("button", { name: "End meeting for everyone" }).click();
  await expect(two.getByTestId("meeting-status")).toContainText(/ended/i, { timeout: 15000 });
  await expect(two.getByTestId("connection")).toHaveCount(0);
  // The Playwright browser fixture owns these contexts and closes the browser after
  // assertions. Explicit LiveKit room end above prevents lingering room state.
});

test("configured voice agent dispatch and proposal become visible", async ({ browser }) => {
  test.skip(process.env.TELLSMITH_E2E_AGENT !== "1", "BLOCKED: requires live provider credentials and an exercised spoken turn");
  const expectedTitle = process.env.TELLSMITH_E2E_EXPECTED_PROPOSAL;
  test.skip(!expectedTitle, "BLOCKED: set TELLSMITH_E2E_EXPECTED_PROPOSAL after a real spoken proposal");
  const proposalTitle = expectedTitle ?? "";
  const context = await browser.newContext({ permissions: ["microphone"] });
  await account(context);
  const org = await post(context, "/organizations", { name: "Agent team", slug: `agent-${randomUUID()}` });
  const project = await post(context, `/organizations/${org.id}/projects`, { name: "Agent evidence", slug: "agent-evidence" });
  const session = await post(context, `/projects/${project.id}/live-sessions`);
  const page = await context.newPage();
  await page.goto(`http://localhost:3011/workspace/live/${project.id}?session=${session.id}`);
  await page.getByRole("button", { name: "Join meeting", exact: true }).click();
  await page.getByRole("button", { name: "Enable voice AI", exact: true }).click();
  await expect(page.getByTestId("ai-state")).toHaveText(/connecting|listening|thinking|speaking/,{ timeout: 30000 });
  await expect(page.getByText(proposalTitle, { exact: false })).toBeVisible({ timeout: 120000 });
  // Handoff records moved from the Approved tab into Details (top bar "…" menu).
  await page.getByRole("button", { name: "More" }).click();
  await page.getByRole("menuitem", { name: "Details" }).click();
  await expect(page.getByRole("dialog").getByText(/Waiting for approval/)).toBeVisible();
  await context.close();
});
