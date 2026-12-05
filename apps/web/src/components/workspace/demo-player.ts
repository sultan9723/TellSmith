"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { buildStates, type StoryEvent, type StoryState } from "./demo-story";

/**
 * Plays a story: shows `states[step]` and moves to the next step after that
 * event's delay. Pure timing; it knows nothing about the screen.
 *
 * With `reducedMotion` the end state is shown straight away and nothing plays
 * until the visitor presses Replay.
 */
export function useStoryPlayer(events: StoryEvent[], { enabled, reducedMotion, loop = false }: { enabled: boolean; reducedMotion: boolean; loop?: boolean }) {
  const states = useMemo(() => buildStates(events), [events]);
  const last = events.length;
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [replayed, setReplayed] = useState(false);

  const frozen = reducedMotion && !replayed;
  const shown = frozen ? last : step;
  const done = shown >= last;
  const running = enabled && playing && !frozen && !done;

  useEffect(() => {
    if (!running) return;
    const timer = window.setTimeout(() => setStep(value => Math.min(value + 1, last)), events[step].delay);
    return () => window.clearTimeout(timer);
  }, [running, step, last, events]);

  // Ambient mode: hold the finished call for a moment, then start over.
  useEffect(() => {
    if (!loop || !enabled || frozen || !done) return;
    const timer = window.setTimeout(() => setStep(0), 5000);
    return () => window.clearTimeout(timer);
  }, [loop, enabled, frozen, done]);

  const pause = useCallback(() => setPlaying(false), []);
  const play = useCallback(() => {
    // Resuming from the frozen end state means starting again.
    setReplayed(true);
    setPlaying(true);
  }, []);
  const replay = useCallback(() => {
    setReplayed(true);
    setStep(0);
    setPlaying(true);
  }, []);
  const skip = useCallback(() => {
    setStep(last);
    setPlaying(false);
  }, [last]);

  const state: StoryState = states[shown];
  const label = shown > 0 ? events[shown - 1].label : "";
  return { state, step: shown, total: last, running, done, label, play, pause, replay, skip };
}
