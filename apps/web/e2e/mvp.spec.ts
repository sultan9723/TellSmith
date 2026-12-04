import { test, expect } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import type { AnalysisRun } from "../src/lib/api";
import { mergeAnalysisRuns } from "../src/lib/analysis-history";

test("locked configuration to build results (fixture transport, not n8n)", async ({ page, context }) => {
  const api = "http://localhost:8011/api/v1";
  const auth = await context.request.post(`${api}/auth/register`, { data: {
    email: `build-${randomUUID()}@example.com`, password: "mvp-test-passphrase-123",
  } });
  expect(auth.status()).toBe(201);
  const headers = { Origin: "http://localhost:3011", "X-CSRF-Token": (await auth.json()).csrf_token };
  const post = async (route: string, data?: unknown) => {
    const response = await context.request.post(api + route, { data, headers });
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json();
  };
  const org = await post("/organizations", { name: "Build fixture", slug: `build-${randomUUID()}` });
  const project = await post(`/organizations/${org.id}/projects`, { name: "Build fixture", slug: "build" });
  const session = await post(`/projects/${project.id}/live-sessions`);
  await post(`/live-sessions/${session.id}/engineer-binding`, { external_participant_id: "fixture-engineer" });
  const item = await post(`/live-sessions/${session.id}/scope-items`, { title: "NA lead solution", body: "Route NA leads; reject other regions." });
  await page.goto(`/workspace/live/${project.id}?session=${session.id}`);
  const article = page.locator(".scope-grid article").filter({ hasText: "NA lead solution" });
  await article.getByRole("button", { name: "Needs work", exact: true }).click();
  await page.getByLabel("Structured build configuration (JSON)").fill(JSON.stringify({
    automation_pattern: "lead_validation_routing", name: "Synthetic NA routing", trigger: { type: "webhook" },
    systems: [{ name: "mock-crm", kind: "crm", url: "http://mock-crm:8080/v1/updates" }],
    required_fields: ["name", "email", "region"],
    field_mappings: ["name", "email", "region"].map(field => ({ source: field, target: field })),
    routing_rules: [{ condition: 'region == "NA"', action: "route to north-america" }],
    actions: [{ type: "http_post", method: "POST", system: "mock-crm" }],
    failure_behavior: "Reject unsupported regions and require HTTP 202.", missing_details: [],
    evidence: [{ excerpt: "Route NA leads to north-america and reject unsupported regions.", source_id: "fixture" }],
  }));
  await page.getByRole("button", { name: "Save edit", exact: true }).click();
  await article.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("tab", { name: /Locked/ }).click();
  await article.getByLabel("Select for build").check();
  const submitting = page.waitForResponse(response => response.url().endsWith("/automation-builds") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Build and test", exact: true }).click();
  const build = await (await submitting).json();
  expect(build.status).toBe("queued");
  const duplicate = await post(`/live-sessions/${session.id}/automation-builds`, { scope_item_ids: [item.id], idempotency_key: "different-click" });
  expect(duplicate.id).toBe(build.id);
  await expect(page.getByTestId("scope-build")).toContainText("Build passed", { timeout: 20000 });
  const saved = await (await context.request.get(`${api}/automation-builds/${build.id}`)).json();
  expect(Object.keys(saved.test_results)).toHaveLength(5);
  for (const result of Object.values(saved.test_results) as { verdict: string; evidence_kind: string }[]) {
    expect(result.verdict).toBe("passed");
    expect(result.evidence_kind).toBe("fixture");
  }
  await expect(page.getByTestId("working-preview")).toContainText("Run test", { timeout: 10000 });
  await page.getByTestId("working-preview").getByText("Advanced", { exact: true }).click();
  await page.getByLabel("Sample lead as JSON").fill('{"name":"Ada","email":"ada@example.com","region":"NA"}');
  await page.getByRole("button", { name: "Run test", exact: true }).click();
  await expect(page.getByTestId("preview-results")).toContainText("fixture-valid_na", { timeout: 10000 });
  // The generated bundle is loaded by the page's persisted-build refresh;
  // reload here also verifies the code-backed preview survives navigation.
  await page.reload();
  await expect(page.getByTestId("generated-app-preview")).toBeVisible({ timeout: 10000 });
  const generated = page.frameLocator('iframe[title="Generated lead intake preview version 1"]');
  await expect(generated.getByRole("heading", { name: "Lead intake" })).toBeVisible();
  await generated.getByLabel("Name").fill("Ada");
  await generated.getByLabel("Email").fill("ada@example.com");
  await generated.getByLabel("Region").fill("NA");
  await generated.getByRole("button", { name: "Submit synthetic lead" }).click();
  await expect(generated.getByText("Lead accepted and routed to north-america")).toBeVisible();
  await generated.getByLabel("Region").fill("EU");
  await generated.getByRole("button", { name: "Submit synthetic lead" }).click();
  await expect(generated.getByText("Rejected: unsupported region")).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("preview-results")).toContainText("fixture-valid_na", { timeout: 10000 });
  await expect(page.frameLocator('iframe[title="Generated lead intake preview version 1"]').getByRole("heading", { name: "Lead intake" })).toBeVisible();
  await test.info().attach("fixture-build.json", { body: JSON.stringify(saved, null, 2), contentType: "application/json" });
});

test("analysis history upserts duplicate and overlapping run responses", () => {
  const makeRun = (overrides: Partial<AnalysisRun>): AnalysisRun => ({
    id: "run-1", organization_id: "org", project_id: "project", live_session_id: "session",
    requested_by_user_id: "user", provider: "test", model: "test", prompt_version: "p1",
    schema_version: "s1", status: "queued", attempts: 1, max_attempts: 3,
    created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:01Z",
    started_at: null, completed_at: null, error_code: null, error_message: null,
    parent_run_id: null, result: null, ...overrides,
  });
  const queued = makeRun({});
  const running = makeRun({ status: "running", updated_at: "2026-01-01T00:00:02Z" });
  const retry = makeRun({ id: "run-2", created_at: "2026-01-01T00:00:02Z", parent_run_id: "run-1" });
  expect(mergeAnalysisRuns([], [queued, queued])).toHaveLength(1);
  expect(mergeAnalysisRuns([running], [queued])[0].status).toBe("running");
  expect(mergeAnalysisRuns([queued], [running])).toHaveLength(1);
  expect(mergeAnalysisRuns([queued], [running, retry]).map(run => run.id)).toEqual(["run-2", "run-1"]);
});

test("text to persisted approved requirement and immutable Markdown handoff", async ({ page, context }) => {
  const api = "http://localhost:8011/api/v1";
  const registration = await context.request.post(`${api}/auth/register`, { data: {
    email: `mvp-${randomUUID()}@example.com`, password: "mvp-test-passphrase-123",
  } });
  expect(registration.status()).toBe(201);
  const headers = { Origin: "http://localhost:3011", "X-CSRF-Token": (await registration.json()).csrf_token };
  const post = async (route: string, data?: unknown) => {
    const response = await context.request.post(api + route, { data, headers });
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json();
  };
  const org = await post("/organizations", { name: "MVP acceptance", slug: `mvp-${randomUUID()}` });
  const project = await post(`/organizations/${org.id}/projects`, { name: "Text handoff", slug: "text" });
  const session = await post(`/projects/${project.id}/live-sessions`);
  await page.goto(`/workspace/live/${project.id}?session=${session.id}`);
  // Voice AI is unavailable in the harness, so the voice assistant panel is hidden.
  await expect(page.locator("aside[aria-label=\"Voice assistant\"]")).toHaveCount(0);
  await expect(page.locator("main").getByRole("alert")).toHaveCount(0);
  const statement = "Only export approved records. Customers must not be required to use SSO.";
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByRole("menuitem", { name: "Paste notes" }).click();
  await page.getByLabel("Conversation text").fill(statement);
  await page.getByLabel("Source identifier (optional)").fill("mvp-notes");
  const submitted = page.waitForResponse(response => response.url().endsWith("/text-analysis") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Draft requirements" }).click();
  const run = await (await submitted).json();
  expect(run.status).toBe("queued");
  await expect(page.getByRole("status").filter({ hasText: "Analysis run" })).toContainText("queued");
  await expect(page.getByTestId("text-analysis-result")).toContainText(statement, { timeout: 15000 });
  await expect(page.getByTestId("connection")).toHaveCount(0);
  await page.reload();
  await page.getByText("Analysis run history", { exact: true }).click();
  const history = page.locator("details").filter({ hasText: "Analysis run history" });
  await expect(history.locator("li")).toHaveCount(1);
  await page.getByRole("button", { name: "Open result" }).click();
  await expect(page.getByTestId("text-analysis-result")).toContainText(statement);
  const saving = page.waitForResponse(response => response.url().endsWith("/artifacts") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Save proposed requirement" }).click();
  const artifact = await (await saving).json();
  expect(artifact.body.provenance.source_id).toBe("mvp-notes");
  await page.getByRole("button", { name: /Approved record export/ }).click();
  await page.getByRole("button", { name: "Approve record", exact: true }).click();
  const creating = page.waitForResponse(response => response.url().endsWith("/development-task") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Create development task" }).click();
  const task = await (await creating).json();
  const criteria = "Export contains approved records only and works without SSO.";
  await page.getByLabel("Confirm acceptance criteria (one per line)").fill(criteria);
  await page.getByRole("button", { name: "Confirm criteria and mark ready" }).click();
  await page.getByRole("button", { name: "Preview handoff" }).click();
  const preview = page.getByTestId("task-detail").locator("details").filter({ hasText: "Handoff preview" });
  for (const expected of [task.id, artifact.id, statement, "mvp-notes", criteria]) await expect(preview).toContainText(expected);
  await expect(preview).not.toContainText("standard requirement");
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.getByRole("button", { name: "Copy Markdown" }).click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toContain(task.id);
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download Markdown" }).click();
  await (await download).saveAs(test.info().outputPath("handoff.md"));
  const persisted = await (await context.request.get(`${api}/development-tasks/${task.id}`)).json();
  expect(persisted.status).toBe("ready");
  expect(persisted.requirement_snapshot).toEqual(task.requirement_snapshot);
  expect((await (await context.request.get(`${api}/live-sessions/${session.id}/ai-agent`)).json()).status).toBe("disabled");
});

test("approved lead automation exports and records controlled mock evidence", async ({ page, context }) => {
  const api = "http://localhost:8011/api/v1";
  const registration = await context.request.post(`${api}/auth/register`, { data: {
    email: `automation-${randomUUID()}@example.com`, password: "mvp-test-passphrase-123",
  } });
  expect(registration.status()).toBe(201);
  const headers = { Origin: "http://localhost:3011", "X-CSRF-Token": (await registration.json()).csrf_token };
  const post = async (route: string, data?: unknown) => {
    const response = await context.request.post(api + route, { data, headers });
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json();
  };
  const org = await post("/organizations", { name: "Automation MVP", slug: `automation-${randomUUID()}` });
  const project = await post(`/organizations/${org.id}/projects`, { name: "Inbound lead routing", slug: "lead-routing" });
  const session = await post(`/projects/${project.id}/live-sessions`);
  await page.goto(`/workspace/live/${project.id}?session=${session.id}`);
  const notes = "Inbound lead arrives by webhook. Validate name, email, and region. Route NA leads to north-america and update the mock CRM. Record failures.";
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByRole("menuitem", { name: "Paste notes" }).click();
  await page.getByLabel("Conversation text").fill(notes);
  await page.getByLabel("Source identifier (optional)").fill("lead-notes");
  await page.getByRole("button", { name: "Draft requirements" }).click();
  await expect(page.getByTestId("automation-spec")).toContainText("Inbound lead routing", { timeout: 15000 });
  await page.getByRole("button", { name: "Save proposed requirement" }).click();
  await page.getByRole("button", { name: /Inbound lead automation/ }).click();
  await page.getByRole("button", { name: "Approve record", exact: true }).click();
  await page.getByRole("button", { name: "Export workflow file" }).click();
  await expect(page.getByTestId("automation-delivery")).toContainText("n8n-nodes-base.webhook");
  const preview = page.getByTestId("automation-delivery").locator("details").filter({ hasText: "Workflow file" }).locator("pre");
  const exported = JSON.parse(await preview.innerText()) as { meta?: { tellsmith_artifact_id?: string; approved_spec_hash?: string } };
  const exportDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download workflow file" }).click();
  const download = await exportDownload;
  expect(download.suggestedFilename()).toContain(exported.meta?.tellsmith_artifact_id ?? "");
  const downloadPath = await download.path();
  expect(downloadPath).toBeTruthy();
  const downloaded = JSON.parse(await readFile(downloadPath!, "utf8")) as { meta?: { tellsmith_artifact_id?: string; approved_spec_hash?: string } };
  expect(downloaded.meta?.tellsmith_artifact_id).toBe(exported.meta?.tellsmith_artifact_id);
  expect(downloaded.meta?.approved_spec_hash).toBe(exported.meta?.approved_spec_hash);
  await page.getByRole("button", { name: "Run with sample data" }).click();
  await expect(page.getByTestId("automation-delivery")).toContainText("mock-crm-", { timeout: 10000 });
  await page.getByLabel("Sample lead (JSON)").fill('{"name":"Ada","region":"NA"}');
  await page.getByRole("button", { name: "Run with sample data" }).click();
  await expect(page.getByTestId("automation-delivery")).toContainText("missing_required_fields");
  await page.getByLabel("Sample lead (JSON)").fill('{"name":"Ada","email":"ada@example.com","region":"NA","simulate_crm_failure":true}');
  await page.getByRole("button", { name: "Run with sample data" }).click();
  await expect(page.getByTestId("automation-delivery")).toContainText("mock_crm_unavailable");
});

test("automatic transcript scope panel uses speaker evidence and survives replay/reload", async ({ page, context, request }) => {
  const api = "http://localhost:8011/api/v1";
  const registration = await context.request.post(`${api}/auth/register`, { data: {
    email: `scope-${randomUUID()}@example.com`, password: "mvp-test-passphrase-123",
  } });
  expect(registration.status()).toBe(201);
  const headers = { Origin: "http://localhost:3011", "X-CSRF-Token": (await registration.json()).csrf_token };
  const post = async (route: string, data?: unknown) => {
    const response = await context.request.post(api + route, { data, headers });
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json();
  };
  const org = await post("/organizations", { name: "Scope acceptance", slug: `scope-${randomUUID()}` });
  const project = await post(`/organizations/${org.id}/projects`, { name: "Live scope", slug: "live-scope" });
  const session = await post(`/projects/${project.id}/live-sessions`);
  await post(`/live-sessions/${session.id}/engineer-binding`, { external_participant_id: "engineer-scope" });

  await page.goto(`/workspace/live/${project.id}?session=${session.id}`);
  await expect(page.locator(".scope-grid")).toBeVisible();
  const latencies: Record<string, number> = {};
  const replayPaceMs = Number(process.env.TELLSMITH_REPLAY_PACE_MS ?? "250");
  // The provider may revise a sentence before it is finalized. The replay
  // resolves that locally and submits only the final text, which is then
  // immutable evidence under the stable line ID.
  const revisedBeforeSubmission = [
    "We should create a queue for urgent requests.",
    "We should create a durable queue for urgent support requests.",
  ];
  expect(revisedBeforeSubmission[1]).toContain("durable queue");
  const submitLine = async (lineId: string, speaker: string, text: string, expected: string) => {
    const started = Date.now();
    await post(`/live-sessions/${session.id}/transcript-lines`, {
      line_id: lineId, speaker_external_participant_id: speaker,
      occurred_at: new Date(Date.now() - 180000 + Number(lineId.replace(/\D/g, "")) * 30000).toISOString(), text,
    });
    await expect(page.locator(".scope-grid")).toContainText(expected, { timeout: 15000 });
    latencies[lineId] = Date.now() - started;
    if (replayPaceMs > 0) await page.waitForTimeout(replayPaceMs);
  };

  await submitLine("scope-1", "client-scope", "We are losing urgent support requests.", "Urgent support problem");
  await submitLine("scope-2", "engineer-scope", revisedBeforeSubmission[1], "Urgent support queue");
  await submitLine("scope-3", "engineer-scope", "Send urgent alerts to Slack.", "Slack alerts");

  const scopeBefore = await (await context.request.get(`${api}/live-sessions/${session.id}/scope-items`)).json();
  const queue = scopeBefore.find((item: { title: string }) => item.title === "Urgent support queue");
  const slack = scopeBefore.find((item: { title: string }) => item.title === "Slack alerts");
  expect(queue?.status).toBe("proposed");
  expect(slack?.status).toBe("proposed");

  const outsider = await request.post(`${api}/auth/register`, { data: {
    email: `outsider-${randomUUID()}@example.com`, password: "mvp-test-passphrase-123",
  } });
  const outsiderHeaders = { Origin: "http://localhost:3011", "X-CSRF-Token": (await outsider.json()).csrf_token };
  const unauthorized = await request.post(`${api}/scope-items/${queue.id}/lock`, { headers: outsiderHeaders });
  expect([403, 404]).toContain(unauthorized.status());

  await submitLine("scope-4", "client-scope", "Skip Slack, email her instead.", "Dropped");
  await submitLine("scope-5", "engineer-scope", "Send urgent email alerts instead.", "Email alerts");
  await submitLine("scope-6", "client-scope", "It is unresolved whether email goes to one person or a group.", "Who should receive the email alerts?");
  const beforeEngineerAction = await (await context.request.get(`${api}/live-sessions/${session.id}/scope-items`)).json();
  expect(beforeEngineerAction.find((item: { title: string }) => item.title === "Email alerts")?.status).toBe("proposed");

  const emailArticle = page.locator(".scope-grid article").filter({ hasText: "Email alerts" }).first();
  await emailArticle.getByRole("button", { name: "Needs work" }).click();
  await emailArticle.locator("input").fill("Email notifications");
  await emailArticle.getByRole("button", { name: "Save edit" }).click();
  await expect(page.locator(".scope-grid")).toContainText("Email notifications");

  const lockArticle = page.locator(".scope-grid article").filter({ hasText: "Urgent support queue" }).first();
  await lockArticle.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("tab", { name: /Locked/ }).click();
  await expect(page.locator(".scope-grid").filter({ hasText: "Urgent support queue" })).toContainText("Urgent support queue");
  const locked = await (await context.request.get(`${api}/live-sessions/${session.id}/scope-items`)).json();
  expect(locked.find((item: { title: string }) => item.title === "Urgent support queue")?.status).toBe("locked");

  for (const [index, line] of [
    ["scope-1", "client-scope", "We are losing urgent support requests."],
    ["scope-2", "engineer-scope", "We should create a queue for urgent requests."],
    ["scope-3", "engineer-scope", "Send urgent alerts to Slack."],
    ["scope-4", "client-scope", "Skip Slack, email her instead."],
    ["scope-5", "engineer-scope", "Send urgent email alerts instead."],
    ["scope-6", "client-scope", "It is unresolved whether email goes to one person or a group."],
  ].entries()) {
    const replay = await context.request.post(`${api}/live-sessions/${session.id}/transcript-lines`, {
      data: { line_id: line[0], speaker_external_participant_id: line[1], occurred_at: new Date(Date.now() + index).toISOString(), text: line[2] }, headers,
    });
    expect(replay.status()).toBe(201);
  }
  const replayed = await (await context.request.get(`${api}/live-sessions/${session.id}/scope-items`)).json();
  expect(new Set(replayed.map((item: { id: string }) => item.id)).size).toBe(replayed.length);
  expect(replayed.filter((item: { title: string }) => item.title === "Slack alerts")).toHaveLength(1);
  expect(replayed.find((item: { title: string }) => item.title === "Slack alerts").status).toBe("rejected");
  await page.reload();
  await expect(page.locator(".scope-grid")).toContainText("Email notifications");
  await expect(page.locator(".scope-grid")).toContainText("Open question");
  expect(Math.max(...Object.values(latencies))).toBeLessThan(30000);
  console.log(`fixture scope latencies ms: ${JSON.stringify(latencies)}`);
});
