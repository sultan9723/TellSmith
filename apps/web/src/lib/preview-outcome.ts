import type { AutomationBuild, AutomationPreviewRun } from "./api";

type RoutingRule = Record<string, unknown>;

function regionFromResult(run: AutomationPreviewRun): string | null {
  const result = run.result as { response?: { payload?: { region?: unknown } } };
  const region = result.response?.payload?.region;
  return typeof region === "string" && region.trim() ? region : null;
}

function routeForRegion(build: AutomationBuild, region: string): string | null {
  const rules = Array.isArray(build.specification.routing_rules) ? build.specification.routing_rules : [];
  const rule = rules.find(value => {
    if (!value || typeof value !== "object") return false;
    const candidate = value as RoutingRule;
    if (candidate.region === region) return true;
    if (typeof candidate.condition !== "string") return false;
    const match = candidate.condition.match(/^\s*region\s*==\s*['\"]([^'\"]+)['\"]\s*$/i);
    return Boolean(match && match[1] === region);
  }) as RoutingRule | undefined;
  if (!rule) return null;
  if (typeof rule.action === "string") return rule.action.replace(/^route\s+to\s+/i, "");
  return typeof rule.queue === "string" ? rule.queue : null;
}

export function previewReceipt(run: AutomationPreviewRun): string | null {
  const result = run.result as { response?: { receipt_id?: unknown; payload?: { receipt_id?: unknown } } };
  const receipt = result.response?.receipt_id ?? result.response?.payload?.receipt_id;
  return typeof receipt === "string" && receipt ? receipt : null;
}

/** Interpret only the verified execution result; routing rules are used solely to name its route. */
export function previewOutcome(build: AutomationBuild, run: AutomationPreviewRun): { label: string; receipt: string } | null {
  if (run.status !== "succeeded") return null;
  const result = run.result as { response?: { accepted_status?: unknown } };
  const receipt = previewReceipt(run);
  if (result.response?.accepted_status !== 202 || !receipt) return null;
  const region = regionFromResult(run);
  if (!region) return null;
  const route = routeForRegion(build, region);
  if (!route) return null;
  return { label: `accepted and routed to ${route}`, receipt };
}
