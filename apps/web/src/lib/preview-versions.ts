export const DEFAULT_PREVIEW_FIELDS = ["name", "email", "region"] as const;

/** Normalize legacy API rows that predate persisted preview_fields metadata. */
export function normalizePreviewFields(value: unknown): string[] {
  if (!Array.isArray(value)) return [...DEFAULT_PREVIEW_FIELDS];
  const fields = value.filter((field): field is string => typeof field === "string" && field.trim().length > 0);
  return fields.length > 0 ? fields : [...DEFAULT_PREVIEW_FIELDS];
}
