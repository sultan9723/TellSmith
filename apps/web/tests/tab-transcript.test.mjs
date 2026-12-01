import test from "node:test";
import assert from "node:assert/strict";
import {
  acceptMessage, bufferText, closeBuffer, dominantSpeaker, emptyBuffer,
  readSegment, TAB_SOURCE,
} from "../src/lib/tab-transcript.ts";

const results = (transcript, { isFinal = true, speechFinal = false, speakers = [] } = {}) => ({
  type: "Results",
  is_final: isFinal,
  speech_final: speechFinal,
  channel: { alternatives: [{ transcript, words: speakers.map(speaker => ({ speaker })) }] },
});

test("ignores interim results, empty text and non-result messages", () => {
  assert.equal(readSegment(results("partial", { isFinal: false })), null);
  assert.equal(readSegment(results("   ")), null);
  assert.equal(readSegment({ type: "Metadata" }), null);
  assert.equal(TAB_SOURCE, "tab-audio-deepgram");
});

test("labels the dominant speaker and normalises whitespace", () => {
  assert.deepEqual(readSegment(results("  We need   an audit trail ", { speakers: [1, 1, 0] })),
    { speaker: "speaker-1", text: "We need an audit trail" });
  assert.equal(readSegment(results("hello")).speaker, "speaker-0");
  assert.equal(dominantSpeaker([]), null);
});

test("buffers several finalized segments into one utterance at speech_final", () => {
  let state = emptyBuffer();
  let out = acceptMessage(state, results("We need the lead routed", { speakers: [2] }), 1000);
  assert.deepEqual(out.utterances, [], "a finalized segment alone must not emit a line");
  state = out.state;

  out = acceptMessage(state, results("to the right rep.", { speechFinal: true, speakers: [2] }), 2000);
  assert.equal(out.utterances.length, 1);
  assert.deepEqual(
    { ...out.utterances[0] },
    { speaker: "speaker-2", text: "We need the lead routed to the right rep.", startedAtMs: 1000, reason: "speech_final" },
  );
  assert.deepEqual(out.state, emptyBuffer(), "buffer clears after flushing");
});

test("flushes the held utterance when diarization switches speaker", () => {
  let out = acceptMessage(emptyBuffer(), results("So what we want is", { speakers: [0] }), 500);
  out = acceptMessage(out.state, results("Can I interrupt there", { speakers: [3] }), 900);
  assert.equal(out.utterances.length, 1);
  assert.equal(out.utterances[0].speaker, "speaker-0");
  assert.equal(out.utterances[0].reason, "speaker_change");
  assert.equal(out.state.speaker, "speaker-3");
  assert.equal(bufferText(out.state), "Can I interrupt there");
});

test("backstop flushes a monologue that never pauses", () => {
  let out = acceptMessage(emptyBuffer(), results("and then", { speakers: [1] }), 0);
  out = acceptMessage(out.state, results("it keeps going", { speakers: [1] }), 30_000);
  assert.equal(out.utterances.length, 1);
  assert.equal(out.utterances[0].reason, "backstop");

  let big = acceptMessage(emptyBuffer(), results("x".repeat(600), { speakers: [1] }), 0);
  big = acceptMessage(big.state, results("y".repeat(600), { speakers: [1] }), 100);
  assert.equal(big.utterances.length, 1);
  assert.ok(big.utterances[0].text.length >= 1000);
});

test("speech_final with no held text emits nothing", () => {
  const out = acceptMessage(emptyBuffer(), { type: "Results", is_final: true, speech_final: true, channel: { alternatives: [{ transcript: "" }] } }, 100);
  assert.deepEqual(out.utterances, []);
});

test("closeBuffer returns a partial utterance when capture stops mid-sentence", () => {
  const out = acceptMessage(emptyBuffer(), results("half a thought", { speakers: [0] }), 10);
  const tail = closeBuffer(out.state, 50);
  assert.equal(tail.text, "half a thought");
  assert.equal(closeBuffer(emptyBuffer(), 50), null);
});
