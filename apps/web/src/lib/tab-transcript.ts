export const TAB_SOURCE = "tab-audio-deepgram";

// A Deepgram "Results" message. `is_final` marks a finalized segment; `speech_final`
// marks the end of an utterance (a pause). A long utterance produces several
// is_final segments before speech_final arrives, so segments must be buffered.
export type DeepgramWord = { speaker?: number };
export type DeepgramMessage = {
  type?: string;
  is_final?: boolean;
  speech_final?: boolean;
  channel?: { alternatives?: Array<{ transcript?: string; words?: DeepgramWord[] }> };
};

export type Segment = { speaker: string; text: string };
export type FlushReason = "speech_final" | "speaker_change" | "backstop";
export type Utterance = { speaker: string; text: string; startedAtMs: number; reason: FlushReason };
export type BufferState = { speaker: string | null; parts: string[]; startedAtMs: number | null };
export type BufferLimits = { maxMs: number; maxChars: number };

export const DEFAULT_LIMITS: BufferLimits = { maxMs: 25_000, maxChars: 1000 };

export function emptyBuffer(): BufferState {
  return { speaker: null, parts: [], startedAtMs: null };
}

export function normalizeTabText(value: string): string {
  return value.replace(/\s+/g, " ").trim();
}

export function dominantSpeaker(words: DeepgramWord[]): number | null {
  const counts = new Map<number, number>();
  for (const word of words) {
    if (typeof word.speaker === "number") counts.set(word.speaker, (counts.get(word.speaker) ?? 0) + 1);
  }
  let best: number | null = null;
  let bestCount = 0;
  for (const [speaker, count] of counts) {
    if (count > bestCount) {
      best = speaker;
      bestCount = count;
    }
  }
  return best;
}

/** Pull a finalized segment out of a message. Interim results are ignored. */
export function readSegment(message: DeepgramMessage): Segment | null {
  if (message.type !== "Results" || message.is_final !== true) return null;
  const alternative = message.channel?.alternatives?.[0];
  const text = normalizeTabText(alternative?.transcript ?? "");
  if (!text) return null;
  const speaker = dominantSpeaker(alternative?.words ?? []);
  return { speaker: `speaker-${speaker ?? 0}`, text };
}

export function bufferText(state: BufferState): string {
  return state.parts.join(" ").trim();
}

function flush(state: BufferState, reason: FlushReason, nowMs: number): Utterance | null {
  const text = bufferText(state);
  if (!text || state.speaker === null) return null;
  return { speaker: state.speaker, text, startedAtMs: state.startedAtMs ?? nowMs, reason };
}

export type BufferResult = { state: BufferState; utterances: Utterance[] };

/**
 * Fold one Deepgram message into the buffer, emitting a complete utterance when
 * the speaker pauses (speech_final), when diarization switches speaker mid-buffer,
 * or when a monologue exceeds the backstop limits.
 */
export function acceptMessage(
  state: BufferState,
  message: DeepgramMessage,
  nowMs: number,
  limits: BufferLimits = DEFAULT_LIMITS,
): BufferResult {
  const segment = readSegment(message);
  const speechFinal = message.type === "Results" && message.speech_final === true;
  const utterances: Utterance[] = [];
  let next = state;

  if (segment) {
    if (next.speaker !== null && segment.speaker !== next.speaker) {
      const done = flush(next, "speaker_change", nowMs);
      if (done) utterances.push(done);
      next = emptyBuffer();
    }
    next = {
      speaker: segment.speaker,
      parts: [...next.parts, segment.text],
      startedAtMs: next.startedAtMs ?? nowMs,
    };
  }

  if (speechFinal) {
    const done = flush(next, "speech_final", nowMs);
    if (done) {
      utterances.push(done);
      next = emptyBuffer();
    }
  } else if (next.startedAtMs !== null) {
    const tooLong = nowMs - next.startedAtMs >= limits.maxMs;
    const tooBig = bufferText(next).length >= limits.maxChars;
    if (tooLong || tooBig) {
      const done = flush(next, "backstop", nowMs);
      if (done) {
        utterances.push(done);
        next = emptyBuffer();
      }
    }
  }

  return { state: next, utterances };
}

/** Flush whatever is held, for when capture stops mid-utterance. */
export function closeBuffer(state: BufferState, nowMs: number): Utterance | null {
  return flush(state, "backstop", nowMs);
}
