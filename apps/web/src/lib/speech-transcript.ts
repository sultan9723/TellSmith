export const SPEECH_SOURCE = "browser-speech";
export const SPEECH_DEDUPE_WINDOW_MS = 4000;

export type SpeechTranscriptResult = { isFinal: boolean; transcript: string };
export type SpeechTranscriptEvent = { results: ArrayLike<SpeechTranscriptResult>; resultIndex?: number };
export type SpeechLineDraft = { key: string; speaker: string; text: string; occurredAt: string };

export function normalizeSpeechText(value: string): string {
  return value.replace(/\s+/g, " ").trim();
}

export function readFinalSpeech(
  event: SpeechTranscriptEvent,
  options: {
    speaker: string;
    occurredAt: string;
    seen: ReadonlyMap<string, number>;
    nowMs?: number;
    dedupeWindowMs?: number;
  },
): SpeechLineDraft | null {
  const windowMs = options.dedupeWindowMs ?? SPEECH_DEDUPE_WINDOW_MS;
  const now = options.nowMs ?? Date.now();
  const start = Math.max(0, event.resultIndex ?? 0);
  const finals: string[] = [];
  for (let index = start; index < event.results.length; index += 1) {
    const result = event.results[index];
    if (!result || result.isFinal !== true) continue;
    const transcript = normalizeSpeechText(result.transcript ?? "");
    if (!transcript || finals.some(value => value.toLowerCase() === transcript.toLowerCase())) continue;
    finals.push(transcript);
  }
  if (!finals.length) return null;
  const text = finals.join(" ").trim();
  const key = `${options.speaker}|${text.toLocaleLowerCase()}`;
  const seenAt = options.seen.get(key);
  if (seenAt !== undefined && now - seenAt < windowMs) return null;
  return { key, speaker: options.speaker, text, occurredAt: options.occurredAt };
}
