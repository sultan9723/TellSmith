/*
 * The sample call as a timed story. Pure data and logic: no React, no animation.
 * The demo screen renders the state at the current step; Framer Motion only
 * animates the changes between two states. That keeps play, pause, replay and
 * "show the end" trivial, and lets this file be tested on its own.
 */

export type StoryReqStatus = "proposed" | "evidence" | "approved" | "dropped";
export type StoryTab = "proposed" | "evidence" | "locked" | "approved";
export type BuildPhase = "idle" | "ready" | "compiling" | "testing" | "passed";

export type StoryReq = { status: StoryReqStatus; line: string | null };

export type StoryState = {
  /** How many transcript lines have been spoken so far. */
  lines: number;
  /** The transcript line currently highlighted (a quote being shown), if any. */
  active: string | null;
  /** Requirements that exist so far, by id. */
  reqs: Record<string, StoryReq>;
  /** Which requirements tab the screen shows. */
  tab: StoryTab;
  /** The requirement whose Approve button is being pressed right now, if any. */
  pressing: string | null;
  /** A requirement that was just dropped, so the screen can show an undo notice. */
  notice: string | null;
  /** Build progress. `cases` is how many sample test cases have passed. */
  build: { phase: BuildPhase; cases: number };
};

export type StoryEvent = {
  /** Milliseconds to wait before this event is applied. */
  delay: number;
  /** Short description, used by tests and for the screen-reader status. */
  label: string;
  apply: (state: StoryState) => StoryState;
};

export type StoryLine = { id: string; text: string };

/** Sample test cases shown during the build. Labelled as a sample on screen. */
export const SAMPLE_CASES = [
  "A $740 refund is held for finance",
  "A $320 refund goes out the same day",
  "A wholesale refund skips the hold",
  "A held refund appears in the daily digest",
  "No decision after 24 hours goes to the finance lead",
] as const;

export const EMPTY_STATE: StoryState = {
  lines: 0,
  active: null,
  reqs: {},
  tab: "proposed",
  pressing: null,
  notice: null,
  build: { phase: "idle", cases: 0 },
};

/** Requirements are drafted right after the line that supports them is spoken. */
const AFTER_LINE: Record<string, { id: string; status: "proposed" | "evidence"; line: string | null }> = {
  l2: { id: "r1", status: "proposed", line: "l2" },
  l5: { id: "r2", status: "proposed", line: "l5" },
  l7: { id: "r3", status: "proposed", line: "l7" },
  l9: { id: "r4", status: "proposed", line: "l9" },
  l10: { id: "r5", status: "proposed", line: "l10" },
  l11: { id: "r6", status: "proposed", line: "l11" },
  // Raised by the engineer, not agreed by the client: no quote, so it is flagged.
  l13: { id: "r7", status: "evidence", line: null },
  l14: { id: "r8", status: "evidence", line: null },
};

/** The client confirms these on the call, in this order. r7 never gets a quote. */
const APPROVAL_ORDER = ["r1", "r2", "r3", "r4", "r5", "r6", "r8"];

/** How long a spoken line stays before the next: a base plus reading time. */
export function lineDelay(text: string): number {
  return Math.min(2200, 650 + text.length * 11);
}

function withReq(state: StoryState, id: string, patch: Partial<StoryReq>): StoryState {
  const current = state.reqs[id] ?? { status: "proposed" as const, line: null };
  return { ...state, reqs: { ...state.reqs, [id]: { ...current, ...patch } } };
}

/**
 * Build the event list. `lines` must be the transcript in speaking order and
 * must end with the line where the client finally confirms wholesale accounts
 * (`finalLineId`), which is what gives requirement r8 its quote.
 */
export function buildStory(lines: StoryLine[], finalLineId: string): StoryEvent[] {
  const events: StoryEvent[] = [];

  lines.forEach((line, index) => {
    events.push({
      delay: index === 0 ? 700 : lineDelay(lines[index - 1].text),
      label: `line ${line.id}`,
      apply: s => ({ ...s, lines: index + 1 }),
    });
    const drafted = AFTER_LINE[line.id];
    if (drafted) {
      events.push({
        delay: 450,
        label: `draft ${drafted.id}`,
        apply: s => ({ ...withReq(s, drafted.id, { status: drafted.status, line: drafted.line }), active: drafted.line ?? s.active, tab: "proposed" }),
      });
    }
  });

  // The client's final confirmation arrives as the last transcript line.
  events.push({
    delay: 600,
    label: `quote r8`,
    apply: s => ({ ...withReq(s, "r8", { status: "proposed", line: finalLineId }), active: finalLineId }),
  });

  // The client confirms each requirement; the engineer approves it.
  APPROVAL_ORDER.forEach((id, index) => {
    events.push({
      delay: index === 0 ? 1300 : 450,
      label: `press ${id}`,
      apply: s => ({ ...s, pressing: id, active: s.reqs[id]?.line ?? s.active }),
    });
    events.push({
      delay: 380,
      label: `approve ${id}`,
      apply: s => ({ ...withReq(s, id, { status: "approved" }), pressing: null }),
    });
  });

  // No agreement, no quote: dropped, so it cannot block or slip into the build.
  events.push({ delay: 900, label: "review r7", apply: s => ({ ...s, tab: "evidence", active: null }) });
  events.push({ delay: 1300, label: "drop r7", apply: s => ({ ...withReq(s, "r7", { status: "dropped" }), notice: "r7" }) });
  events.push({ delay: 1500, label: "show approved", apply: s => ({ ...s, tab: "approved", active: null, notice: null }) });

  // Build and test.
  events.push({ delay: 1200, label: "build ready", apply: s => ({ ...s, build: { phase: "ready", cases: 0 } }) });
  events.push({ delay: 1500, label: "build compiling", apply: s => ({ ...s, build: { phase: "compiling", cases: 0 } }) });
  SAMPLE_CASES.forEach((_, index) => {
    events.push({
      delay: index === 0 ? 1100 : 800,
      label: `case ${index + 1}`,
      apply: s => ({ ...s, build: { phase: "testing", cases: index + 1 } }),
    });
  });
  events.push({ delay: 700, label: "build passed", apply: s => ({ ...s, build: { phase: "passed", cases: SAMPLE_CASES.length } }) });

  return events;
}

/** The state after each event; index 0 is the empty start. */
export function buildStates(events: StoryEvent[]): StoryState[] {
  const states: StoryState[] = [EMPTY_STATE];
  for (const event of events) states.push(event.apply(states[states.length - 1]));
  return states;
}

export function totalDuration(events: StoryEvent[]): number {
  return events.reduce((sum, e) => sum + e.delay, 0);
}

export type Build = StoryState["build"];

/** How long each build phase lasts when the visitor starts a build themselves. */
export function buildStepDelay(build: Build): number {
  return build.phase === "compiling" ? 1100 : 800;
}

/** The next build state after a compile or test step finishes. */
export function nextBuild(build: Build): Build {
  if (build.phase === "compiling") return { phase: "testing", cases: 1 };
  if (build.phase === "testing") {
    return build.cases >= SAMPLE_CASES.length ? { phase: "passed", cases: SAMPLE_CASES.length } : { phase: "testing", cases: build.cases + 1 };
  }
  return build;
}
