export type ScopeExtractionResult = {
  run_id: string;
  status: string;
  error?: string | null;
  items?: string[];
  withdrawn?: string[];
  questions?: string[];
};

export function scopeExtractionState(result: ScopeExtractionResult) {
  return {
    running: result.status === "queued" || result.status === "running",
    failed: result.status === "failed" || result.status === "cancelled",
    message: result.status === "failed" || result.status === "cancelled"
      ? result.error || "Drafting from the transcript did not finish. Please retry."
      : "",
  };
}
