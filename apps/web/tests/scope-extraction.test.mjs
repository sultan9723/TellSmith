import test from "node:test";
import assert from "node:assert/strict";
import { scopeExtractionState } from "../src/lib/scope-extraction.ts";

test("HTTP-success response with failed run displays its safe error", () => {
  assert.deepEqual(scopeExtractionState({ run_id: "run", status: "failed", error: "Evidence could not be validated." }),
    { running: false, failed: true, message: "Evidence could not be validated." });
});
test("queued and running extraction remain loading until a terminal result", () => {
  for (const status of ["queued", "running"]) assert.equal(scopeExtractionState({ run_id: "run", status }).running, true);
  assert.deepEqual(scopeExtractionState({ run_id: "run", status: "succeeded" }), { running: false, failed: false, message: "" });
});
test("failed extraction without server detail provides retry guidance", () => {
  assert.match(scopeExtractionState({ run_id: "run", status: "failed" }).message, /retry/);
});
