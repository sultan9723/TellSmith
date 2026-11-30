export type FeedEvent = { id: string; type: string };
export type FeedRow = { key: string; type: string; label: string; count: number; tone: "normal" | "warning" };

const LABELS: Record<string, string> = {
  "live.session.created": "Meeting created",
  "transcript.line.added": "Transcript line added",
  "scope.item.proposed": "Requirement proposed",
  "scope.item.locked": "Scope locked",
  "scope.item.rejected": "Requirement dropped",
  "scope.item.reproposed": "Requirement re-proposed",
  "scope.item.withdrawn": "Withdrawn in the conversation",
  "scope.item.evidence_unresolved": "Evidence could not be verified",
};

// Events the engineer must notice rather than scroll past.
const WARNING = new Set(["scope.item.evidence_unresolved", "scope.item.withdrawn"]);

export function eventLabel(type: string): string {
  if (LABELS[type]) return LABELS[type];
  const tail = type.split(".").slice(-2).join(" ").replace(/_/g, " ").trim();
  return tail ? tail.charAt(0).toUpperCase() + tail.slice(1) : "Activity";
}

/** Label events and collapse consecutive runs, so 80 line-added events read as one row. */
export function summarizeEvents(events: FeedEvent[]): FeedRow[] {
  const rows: FeedRow[] = [];
  for (const event of events) {
    const last = rows[rows.length - 1];
    if (last && last.type === event.type) {
      last.count += 1;
      continue;
    }
    rows.push({ key: event.id, type: event.type, label: eventLabel(event.type), count: 1, tone: WARNING.has(event.type) ? "warning" : "normal" });
  }
  return rows;
}

export function unresolvedEvidence(configuration: Record<string, unknown> | null | undefined): string[] {
  const value = configuration?.["unresolved_evidence"];
  return Array.isArray(value) ? value.filter((entry): entry is string => typeof entry === "string") : [];
}
