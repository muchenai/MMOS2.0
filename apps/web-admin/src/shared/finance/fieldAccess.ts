import type { Schema } from "../../features/projects/api";
import { contractSourceKeys, financeFieldKeys } from "./fieldKeys";

export type FieldAccess = Schema["FinanceFieldAccess"];
export type FieldAccessMap = Record<string, FieldAccess>;
export type FinanceResource = keyof typeof financeFieldKeys;
export const financeAllowed = (value?: { finance_access?: boolean } | null) => value?.finance_access === true;
export const canReadField = (access: FieldAccessMap | undefined, key: string) => ["full", "masked"].includes(access?.[key]?.read ?? "hidden");
export const canEditField = (access: FieldAccessMap | undefined, key: string) => access?.[key]?.read === "full" && access[key].editable === true;
export const canOpenOriginal = (access: FieldAccessMap | undefined, key: string) => access?.[key]?.read === "full" && access[key].exportable === true;
export const canSearchInvoiceFields = (access?: FieldAccessMap) => ["project_code", "project_name", "customer_name", "acceptance_no"].every(key => access?.[key]?.read === "full");
export function financeValue<T>(access: FieldAccessMap | undefined, key: string, value: T): T | null {
  return canReadField(access, key) ? value : null;
}
export function editablePayload<T extends object>(access: FieldAccessMap | undefined, values: T): Partial<T> {
  return Object.fromEntries(Object.entries(values).filter(([key, value]) => value !== undefined && canEditField(access, key))) as Partial<T>;
}

export function permittedCashQuery<T extends { date_from?: string; date_to?: string; payer?: string }>(query: T, cash: FieldAccessMap | undefined, overview?: FieldAccessMap): T {
  const dates = cash?.business_date?.read === "full" && (overview === undefined || overview.period?.read === "full");
  const payer = cash?.payer?.read === "full" && (overview === undefined || overview.payer?.read === "full");
  return { ...query, date_from: dates ? query.date_from : undefined, date_to: dates ? query.date_to : undefined, payer: payer ? query.payer : undefined };
}

const aliases: Partial<Record<FinanceResource, Record<string, string>>> = {
  bank_transfer: { outgoing_account_label: 'account_label', incoming_account_label: 'account_label', target_account_label: 'account_label', outgoing_date: 'business_date', incoming_date: 'business_date' },
  bank: { latest_reconciled_at: "as_of_date", company_name: "holder_name", company_id: "holder_name" },
  bank_import: { has_time: "transaction_at" },
  bank_institution: { name: 'bank_name', is_active: 'status' },
  cash: { legacy_funds_kind: "bank_account_id", recorded_actor_name: "recorded_actor", bank_import_batch_id: "source_kind", bank_import_row_id: "source_kind", amount: "allocation_amount", label: "business_label", actor_id: "history_actor", impact: "income" },
  invoice: { company_confirmed_at: "confirmed_at", company_confirmed_by_id: "confirmed_by_name", company_confirmed_by_name: "confirmed_by_name", invoice_file_id: "invoice_file", invoice_file_name: "invoice_file", evidence_file_id: "evidence_file", acceptance_file_id: "acceptance_file", total_amount: "amount", target_amount: "amount", closed_reason: "reason", current_target_amount: "amount", current_target_total_amount: "amount", invoice_status: "status", title: "batch_title", sequence: "batch_title" },
  receipt: { cash_entry_id: "cash_amount" },
  cash_overview: { exclusion_reason: "exclusion_reason", label: "payer" },
  position_cost: { month: "effective_month", hourly_cost_display: "hourly_cost", original_file_id: "original_file", original_name: "original_file", submitted_file_id: "submitted_file", submitted_name: "submitted_file", actor_id: "actor_name", position_id: "position_name", start: "interval_start", end: "interval_end" },
  contract: { source_updated_at: "updated_at" },
  finance_approval: { event_status: "source_status" },
};
const originalKeys = new Set(["invoice_file_id", "invoice_file_name", "evidence_file_id", "acceptance_file_id", "evidence_url", "reversal_evidence_url", "acceptance_url", "material_url", "source_entry_url", "original_file_id", "original_name", "submitted_file_id", "submitted_name"]);
export function financeFieldKey(resource: FinanceResource, key: string): string | undefined {
  const canonical = aliases[resource]?.[key] ?? key;
  return (financeFieldKeys[resource] as readonly string[]).includes(canonical) ? canonical : undefined;
}

/** Finite financial facts are scrubbed before they enter component state.
 * Project monetary projections use dedicated endpoints and never call this helper.
 */
export function projectFinancialResponse<T>(resource: FinanceResource, value: T): T {
  function visit(input: unknown, parentKey = "", inheritedAccess?: FieldAccessMap): unknown {
    if (Array.isArray(input)) return input.map(item => visit(item, parentKey, inheritedAccess));
    if (!input || typeof input !== "object") return input;
    const row = input as Record<string, unknown>;
    const access = (row.field_access as FieldAccessMap | undefined) ?? (['bank_import', 'bank_transfer'].includes(resource) ? inheritedAccess : undefined);
    const output: Record<string, unknown> = {};
    for (const [key, item] of Object.entries(row)) {
      if (key === "field_access") { output[key] = item; continue; }
      if (resource === 'bank' && key === 'company_options') {
        output[key] = canEditField(access, 'holder_name') ? item : [];
        continue;
      }
      if (resource === 'bank_import' && key === 'candidate_entry_ids' && !['transaction_at', 'income', 'expense'].every(name => access?.[name]?.read === 'full')) { output[key] = []; continue; }
      if (resource === "cash" && key === "impact" && !["income", "expense"].every(name => access?.[name]?.read === "full")) { output[key] = null; continue; }
      if (key.startsWith("can_") && !Object.keys(access ?? {}).length) { output[key] = false; continue; }
      if (resource === "finance_approval" && key === "fields") continue;
      if (resource === "contract" && (key === "values" || key === "field_status")) {
        output[key] = Object.fromEntries(Object.entries((item ?? {}) as Record<string, unknown>).map(([slot, fact]) => {
          const canonical = contractSourceKeys[slot];
          const readable = canonical && canReadField(access, canonical);
          const original = ["scan", "signed_attachment", "attachment_url", "scan_attachment", "processing_file", "application_number"].includes(canonical);
          return [slot, readable && (!original || canOpenOriginal(access, canonical)) ? fact : null];
        }));
        continue;
      }
      let canonical = aliases[resource]?.[key] ?? key;
      if (resource === "invoice" && parentKey === "history" && key === "status") canonical = "handoff_status";
      if (resource === "cash_overview" && key === "amount") canonical = parentKey.includes("payer") ? "payer_amount" : "category_amount";
      if (resource === "cash_overview" && key === "reason") canonical = "exclusion_reason";
      if (resource === "finance_approval" && parentKey === "payment_details" && key === "amount") canonical = "payment_amount";
      const protectedField = (financeFieldKeys[resource] as readonly string[]).includes(canonical);
      if (protectedField && !canReadField(access, canonical)) { output[key] = Array.isArray(item) ? [] : null; continue; }
      if (originalKeys.has(key) && !canOpenOriginal(access, canonical)) { output[key] = null; continue; }
      if (key === "attachments" && (resource === "contract" || resource === "finance_approval")) {
        output[key] = (Array.isArray(item) ? item : []).filter(attachment => {
          const a = attachment as Record<string, unknown>;
          return canOpenOriginal(a.field_access as FieldAccessMap | undefined, resource === "contract" ? String(a.field_key) : "attachments");
        }).map(attachment => visit(attachment, key));
        continue;
      }
      output[key] = visit(item, key, access);
    }
    return output;
  }
  return visit(value) as T;
}

export function financialResponse<T>(promise: Promise<T>, resource: FinanceResource): Promise<T> {
  return promise.then(value => projectFinancialResponse(resource, value));
}
