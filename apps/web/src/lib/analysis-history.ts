import type { AnalysisRun } from "./api";

/** Merge server responses without duplicating runs or regressing newer state. */
export function mergeAnalysisRuns(current: AnalysisRun[], incoming: AnalysisRun[]): AnalysisRun[] {
  const byId = new Map(current.map(run => [run.id, run]));
  for (const run of incoming) {
    const previous = byId.get(run.id);
    if (!previous || Date.parse(run.updated_at) >= Date.parse(previous.updated_at)) byId.set(run.id, run);
  }
  return [...byId.values()].sort((left, right) => Date.parse(right.created_at) - Date.parse(left.created_at));
}

export function upsertAnalysisRun(current: AnalysisRun[], incoming: AnalysisRun): AnalysisRun[] {
  return mergeAnalysisRuns(current, [incoming]);
}
