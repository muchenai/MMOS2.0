import { financeFieldKeys } from "../shared/finance/fieldKeys";
import type { FieldAccessMap, FinanceResource } from "../shared/finance/fieldAccess";

/** Explicit LEGACY fixture metadata. Tests for absent metadata pass an explicit empty map. */
export function fullFinanceAccess(resource: FinanceResource): FieldAccessMap {
  return Object.fromEntries(financeFieldKeys[resource].map(key => [key, { read: "full", editable: true, exportable: true }]));
}
export function withFinanceFields<T>(value: T, resource: FinanceResource): T {
  if (Array.isArray(value)) return value.map(item => withFinanceFields(item, resource)) as T;
  if (!value || typeof value !== "object") return value;
  const data = value as Record<string, unknown>;
  return Object.fromEntries([
    ["field_access", data.field_access ?? fullFinanceAccess(resource)],
    ...Object.entries(data).map(([key, item]) => [key, ["field_access", "recalculation_summary", "summary", "values", "field_status"].includes(key) ? item : withFinanceFields(item, resource)]),
  ]) as T;
}
