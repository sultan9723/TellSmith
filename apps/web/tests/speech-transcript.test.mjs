import test from "node:test";
import assert from "node:assert/strict";
import { normalizeSpeechText, readFinalSpeech, SPEECH_DEDUPE_WINDOW_MS } from "../src/lib/speech-transcript.ts";

test("collects only final speech results and joins them once", () => {
  const draft = readFinalSpeech(
    { results: [
      { isFinal: false, transcript: "interim client words" },
      { isFinal: true, transcript: "  The client needs  " },
      { isFinal: true, transcript: "an audit trail" },
    ] },
    { speaker: "client-7", occurredAt: "2026-11-25T12:00:00.000Z", seen: new Map(), nowMs: 1000 },
  );

  assert.equal(normalizeSpeechText("  a   b\n c "), "a b c");
  assert.equal(draft?.text, "The client needs an audit trail");
  assert.equal(draft?.speaker, "client-7");
  assert.equal(draft?.key, "client-7|the client needs an audit trail");
});

test("deduplicates the same final phrase inside the window and allows it later", () => {
  const seen = new Map();
  const event = { results: [{ isFinal: true, transcript: "Ship it" }] };
  const options = { speaker: "engineer-2", occurredAt: "2026-11-25T12:00:01.000Z", seen, nowMs: 10000 };

  const first = readFinalSpeech(event, options);
  assert.ok(first);
  seen.set(first.key, options.nowMs);

  assert.equal(readFinalSpeech(event, { ...options, nowMs: 10000 + SPEECH_DEDUPE_WINDOW_MS - 1 }), null);
  assert.ok(readFinalSpeech(event, { ...options, nowMs: 10000 + SPEECH_DEDUPE_WINDOW_MS }));
});
