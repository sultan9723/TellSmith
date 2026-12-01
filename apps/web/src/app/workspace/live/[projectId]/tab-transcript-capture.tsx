"use client";

import { useLocalParticipant } from "@livekit/components-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { postTranscriptLine, request, type TranscriptLine } from "@/lib/api";
import {
  acceptMessage, closeBuffer, emptyBuffer,
  TAB_SOURCE, type BufferState, type DeepgramMessage, type Utterance,
} from "@/lib/tab-transcript";

const IDLE_MESSAGE = "Share a meeting tab with its audio to start capturing.";

// Captures a shared browser tab's audio plus the engineer's microphone, streams the mix to
// Deepgram with speaker labels, and saves each complete utterance as a transcript line.
// Muting the microphone in the meeting controls disconnects only the microphone from the
// mix: the client's audio arrives through the shared tab and keeps being transcribed.
export function TabTranscriptCapture({ sessionId, active, onLine }: {
  sessionId: string;
  active: boolean;
  onLine: (line: TranscriptLine) => void;
}) {
  const { isMicrophoneEnabled } = useLocalParticipant();
  const [running, setRunning] = useState(false);
  const [message, setMessage] = useState(IDLE_MESSAGE);
  const stopRef = useRef<(() => void) | null>(null);
  const onLineRef = useRef(onLine);
  const bufferRef = useRef<BufferState>(emptyBuffer());
  const micSourceRef = useRef<AudioNode | null>(null);
  const mixRef = useRef<AudioNode | null>(null);
  const micConnectedRef = useRef(false);

  useEffect(() => { onLineRef.current = onLine; }, [onLine]);

  const postUtterance = useCallback((utterance: Utterance) => {
    void postTranscriptLine(sessionId, {
      line_id: crypto.randomUUID(),
      speaker_external_participant_id: utterance.speaker,
      occurred_at: new Date(utterance.startedAtMs).toISOString(),
      text: utterance.text,
      source: TAB_SOURCE,
    })
      .then(line => onLineRef.current(line))
      .catch(() => setMessage("Could not save a transcript line. Check the connection; capture is still running."));
  }, [sessionId]);

  const stop = useCallback((reason: string) => {
    const tail = closeBuffer(bufferRef.current, Date.now());
    bufferRef.current = emptyBuffer();
    if (tail) postUtterance(tail);
    const teardown = stopRef.current;
    stopRef.current = null;
    teardown?.();
    setRunning(false);
    setMessage(reason);
  }, [postUtterance]);

  useEffect(() => {
    if (!active && stopRef.current) stop("Capture stopped because the session is no longer active.");
  }, [active, stop]);

  // Mute gates the microphone only. Tab audio is unaffected.
  useEffect(() => {
    const mic = micSourceRef.current;
    const mix = mixRef.current;
    if (!mic || !mix) return;
    if (isMicrophoneEnabled && !micConnectedRef.current) {
      mic.connect(mix);
      micConnectedRef.current = true;
    } else if (!isMicrophoneEnabled && micConnectedRef.current) {
      try { mic.disconnect(mix); } catch { /* already detached */ }
      micConnectedRef.current = false;
    }
  }, [isMicrophoneEnabled]);

  useEffect(() => () => {
    stopRef.current?.();
    stopRef.current = null;
  }, []);

  const start = useCallback(async () => {
    const teardowns: Array<() => void> = [];
    const teardown = () => {
      micSourceRef.current = null;
      mixRef.current = null;
      micConnectedRef.current = false;
      while (teardowns.length) {
        try { teardowns.pop()?.(); } catch { /* best effort cleanup */ }
      }
    };
    const aborted = () => stopRef.current !== teardown;
    stopRef.current = teardown;
    bufferRef.current = emptyBuffer();
    setRunning(true);
    setMessage("Waiting for you to pick a tab and tick Share tab audio…");

    try {
      if (!navigator.mediaDevices?.getDisplayMedia || typeof MediaRecorder === "undefined") {
        throw new Error("This browser cannot capture tab audio. Use desktop Chrome or Edge.");
      }
      const display = await navigator.mediaDevices.getDisplayMedia({ audio: true, video: true });
      teardowns.push(() => display.getTracks().forEach(track => track.stop()));
      if (aborted()) return teardown();
      const tabAudio = display.getAudioTracks()[0];
      if (!tabAudio) throw new Error("No tab audio was shared. Pick a tab and tick Share tab audio.");
      display.getVideoTracks().forEach(track => track.stop());
      tabAudio.addEventListener("ended", () => {
        if (stopRef.current === teardown) stop("Tab sharing ended. Start capture again to continue.");
      });

      const mic = await navigator.mediaDevices.getUserMedia({ audio: true });
      teardowns.push(() => mic.getTracks().forEach(track => track.stop()));
      if (aborted()) return teardown();

      const context = new AudioContext();
      teardowns.push(() => { void context.close(); });
      const mixed = context.createMediaStreamDestination();
      context.createMediaStreamSource(new MediaStream([tabAudio])).connect(mixed);
      const micSource = context.createMediaStreamSource(mic);
      micSourceRef.current = micSource;
      mixRef.current = mixed;
      if (isMicrophoneEnabled) {
        micSource.connect(mixed);
        micConnectedRef.current = true;
      }

      const grant = await request<{ access_token: string; model: string }>(
        `/live-sessions/${sessionId}/transcription-token`,
        { method: "POST" },
        true,
      );
      if (aborted()) return teardown();

      // endpointing makes Deepgram mark the end of an utterance with speech_final,
      // which is what lets whole sentences be assembled instead of fragments.
      const query = new URLSearchParams({
        model: grant.model, diarize: "true", smart_format: "true",
        punctuate: "true", interim_results: "false", endpointing: "300",
      });
      // Browsers cannot set an Authorization header on a WebSocket, so the JWT travels as a
      // subprotocol. A JWT uses the bearer scheme; "token" is for a raw API key.
      // The token only has to be valid at the handshake; the socket then stays open.
      const socket = new WebSocket(`wss://api.deepgram.com/v1/listen?${query.toString()}`, ["bearer", grant.access_token]);
      teardowns.push(() => {
        socket.onmessage = null;
        socket.onclose = null;
        socket.close();
      });

      const recorder = new MediaRecorder(mixed.stream);
      teardowns.push(() => { if (recorder.state !== "inactive") recorder.stop(); });
      recorder.ondataavailable = event => {
        if (event.data.size > 0 && socket.readyState === WebSocket.OPEN) socket.send(event.data);
      };

      socket.onopen = () => {
        if (aborted()) return;
        recorder.start(250);
        setMessage("Capturing. Each complete sentence becomes a transcript line, labelled by speaker.");
      };
      socket.onmessage = event => {
        let payload: DeepgramMessage;
        try {
          payload = JSON.parse(String(event.data)) as DeepgramMessage;
        } catch {
          return;
        }
        const { state, utterances } = acceptMessage(bufferRef.current, payload, Date.now());
        bufferRef.current = state;
        for (const utterance of utterances) postUtterance(utterance);
      };
      socket.onclose = () => {
        if (stopRef.current === teardown) stop("Transcription connection closed. Start capture again to continue.");
      };
    } catch (error) {
      if (stopRef.current === teardown) {
        stop(error instanceof Error ? error.message : "Could not start tab capture.");
      } else {
        teardown();
      }
    }
  }, [isMicrophoneEnabled, postUtterance, sessionId, stop]);

  return (
    <div className="stack" style={{ gap: 6 }}>
      <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }} onClick={() => (running ? stop("Capture stopped.") : void start())} disabled={!running && !active}>
        {running ? "Stop tab capture" : "Start tab capture"}
      </button>
      <p role="status" data-testid="speech-status" className="btn-hint">{message}</p>
      {running && !isMicrophoneEnabled && (
        <p className="btn-hint">Your microphone is muted, so your voice is not being transcribed. Tab audio still is.</p>
      )}
    </div>
  );
}
