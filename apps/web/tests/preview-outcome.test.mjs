import test from "node:test";
import assert from "node:assert/strict";
import { previewOutcome } from "../src/lib/preview-outcome.ts";

const build = {
  specification: {
    routing_rules: [{ condition: "region == 'NA'", action: "route to north-america" }],
  },
};

test("persisted successful NA preview keeps accepted route and receipt after reload", () => {
  const run = {
    status: "succeeded",
    result: {
      execution_id: "132",
      execution_status: "success",
      response: {
        payload: { region: "NA", receipt_id: "mock-crm-9a6de83f43da" },
        accepted_status: 202,
      },
    },
  };
  const beforeReload = previewOutcome(build, run);
  const afterReload = previewOutcome(build, structuredClone(run));
  assert.deepEqual(beforeReload, {
    label: "accepted and routed to north-america",
    receipt: "mock-crm-9a6de83f43da",
  });
  assert.deepEqual(afterReload, beforeReload);
});

test("does not report an accepted route without verified 202 and receipt", () => {
  const run = { status: "succeeded", result: { response: { payload: { region: "NA" }, accepted_status: 201 } } };
  assert.equal(previewOutcome(build, run), null);
});
