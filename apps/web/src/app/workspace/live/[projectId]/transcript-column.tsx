"use client";

import { useEffect, useMemo, useRef } from "react";
import type { TranscriptLine } from "@/lib/api";

type Props = { transcript: TranscriptLine[]; highlightedLineId: string | null; onEvidenceClick?: (lineId: string) => void };

export function TranscriptColumn({ transcript, highlightedLineId }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const speakerNumbers = useMemo(() => {
    const result = new Map<string, number>();
    transcript.forEach(line => { if (!result.has(line.speaker_external_participant_id)) result.set(line.speaker_external_participant_id, result.size + 1); });
    return result;
  }, [transcript]);
  useEffect(() => { if (container.current) container.current.scrollTop = container.current.scrollHeight; }, [transcript.length]);
  return <section className="live-column transcript-column" aria-labelledby="transcript-heading">
    <div className="column-heading"><div><p className="eyebrow">Conversation</p><h2 id="transcript-heading">Transcript</h2></div><span className="count-badge">{transcript.length}</span></div>
    <div className="transcript-scroll" ref={container} aria-live="polite">
      {!transcript.length && <div className="empty-state"><strong>Waiting for the conversation</strong><p>Finalized statements will appear here with their source line.</p></div>}
      {transcript.map(line => {
        const speaker = speakerNumbers.get(line.speaker_external_participant_id) ?? 1;
        return <article key={line.id} id={`transcript-line-${line.line_id}`} className={`transcript-line ${highlightedLineId === line.line_id ? "is-highlighted" : ""}`} data-testid="transcript-line">
          <div className="transcript-meta"><strong>Speaker {speaker}</strong><time dateTime={line.occurred_at}>{new Date(line.occurred_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</time></div>
          <p>{line.text}</p>
        </article>;
      })}
    </div>
  </section>;
}
