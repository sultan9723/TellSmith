import test from "node:test";
import assert from "node:assert/strict";
import { eventLabel, summarizeEvents, unresolvedEvidence } from "../src/lib/activity-feed.ts";

test("collapses consecutive runs of the same event", () => {
  const rows = summarizeEvents([
    { id: "1", type: "transcript.line.added" },
    { id: "2", type: "transcript.line.added" },
    { id: "3", type: "transcript.line.added" },
    { id: "4", type: "scope.item.proposed" },
    { id: "5", type: "transcript.line.added" },
  ]);
  assert.deepEqual(rows.map(r => [r.label, r.count]), [
    ["Transcript line added", 3], ["Requirement proposed", 1], ["Transcript line added", 1],
  ]);
});

test("unverified evidence is flagged as a warning, not buried", () => {
  const [row] = summarizeEvents([{ id: "9", type: "scope.item.evidence_unresolved" }]);
  assert.equal(row.tone, "warning");
  assert.equal(row.label, "Evidence could not be verified");
});

test("unknown event types still get a readable label", () => {
  assert.equal(eventLabel("automation.build.queued"), "Build queued");
  assert.equal(eventLabel(""), "Activity");
});

test("reads unresolved evidence defensively", () => {
  assert.deepEqual(unresolvedEvidence({ unresolved_evidence: ["a", 2, "b"] }), ["a", "b"]);
  assert.deepEqual(unresolvedEvidence({}), []);
  assert.deepEqual(unresolvedEvidence(null), []);
});
