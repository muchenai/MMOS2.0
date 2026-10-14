export const defaultProjectColumnKeys = [
  "project_code", "project_name", "customer_name", "pm_name", "business_type",
  "status", "signing_summary", "confidentiality_level", "risk_level", "started_on", "ended_on", "phase",
  "acceptance_summary", "invoice_status", "receipt_status", "overdue_amount",
] as const;

export type ProjectColumnKey = (typeof defaultProjectColumnKeys)[number];

const required = new Set<ProjectColumnKey>(["project_code", "project_name"]);
const storageKey = (userId: number) => `erp.project-columns.v2.${userId}`;

function normalize(keys: readonly string[]): ProjectColumnKey[] {
  const selected = new Set(keys);
  return defaultProjectColumnKeys.filter((key) => required.has(key) || selected.has(key));
}

export function readProjectColumns(userId: number): ProjectColumnKey[] {
  try {
    const current = localStorage.getItem(storageKey(userId));
    const stored: unknown = JSON.parse(current ?? localStorage.getItem(`erp.project-columns.v1.${userId}`) ?? "null");
    return Array.isArray(stored) && stored.every((item) => typeof item === "string")
      ? normalize(current === null ? [...stored, "signing_summary"] : stored)
      : [...defaultProjectColumnKeys];
  } catch {
    return [...defaultProjectColumnKeys];
  }
}

export function saveProjectColumns(userId: number, keys: readonly string[]): ProjectColumnKey[] {
  const normalized = normalize(keys);
  try {
    localStorage.setItem(storageKey(userId), JSON.stringify(normalized));
  } catch {
    // A browser storage restriction does not prevent applying the current layout.
  }
  return normalized;
}
