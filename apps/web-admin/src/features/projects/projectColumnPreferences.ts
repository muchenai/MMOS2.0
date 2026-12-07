export const defaultProjectColumnKeys = [
  "project_code", "project_name", "is_subproject", "pricing_method", "unit_price", "pm_name", "business_type",
  "status", "signing_summary", "confidentiality_level", "risk_level", "started_on", "ended_on", "phase",
  "acceptance_summary", "invoice_status", "receipt_status", "overdue_amount", "project_group",
] as const;

export const optionalCustomerColumnKeys = ["customer_type", "customer_poc", "customer_pm", "resource_bp"] as const;
export const allProjectColumnKeys = [...defaultProjectColumnKeys, ...optionalCustomerColumnKeys];
export type ProjectColumnKey = (typeof allProjectColumnKeys)[number];

const required = new Set<ProjectColumnKey>(["project_code", "project_name"]);
const storageKey = (userId: number) => `erp.project-columns.v4.${userId}`;

function normalize(keys: readonly string[]): ProjectColumnKey[] {
  const selected = new Set(keys);
  return allProjectColumnKeys.filter((key) => required.has(key) || selected.has(key));
}

export function readProjectColumns(userId: number): ProjectColumnKey[] {
  try {
    const current = localStorage.getItem(storageKey(userId));
    const v3 = localStorage.getItem(`erp.project-columns.v3.${userId}`);
    const v2 = localStorage.getItem(`erp.project-columns.v2.${userId}`);
    const stored: unknown = JSON.parse(current ?? v3 ?? v2 ?? localStorage.getItem(`erp.project-columns.v1.${userId}`) ?? "null");
    return Array.isArray(stored) && stored.every((item) => typeof item === "string")
      ? normalize(
          current === null
            ? [
                ...stored,
                ...(v3 === null && v2 === null ? ["signing_summary"] : []),
                ...(v3 === null ? ["project_group"] : []),
                "is_subproject",
              ]
            : stored,
        )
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
