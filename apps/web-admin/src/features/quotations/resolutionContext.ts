import type { Schema } from "../projects/api";
import { canEditField, canOpenOriginal, canReadField, financeValue, projectFinancialResponse } from "../../shared/finance/fieldAccess";

/** This financial context is separate from the independent project quotation history. */
export function projectResolutionContext(context: Schema["QuotationAdjustmentResolutionContext"]) {
  const access = context.field_access;
  const canResolve = ["amount", "resolution_method", "resolution_reference", "resolution_reason", "resolution_evidence_url"].every(key => canEditField(access, key));
  const canSelectReceipt = canEditField(access, "resolution_receipt");
  const canSelectProject = canEditField(access, "resolution_target_project");
  const adjustment = context.adjustment;
  const adjustmentAccess = adjustment.field_access;
  return {
    ...context,
    available_methods: canResolve ? (context.available_methods ?? []).filter(method => method === "RECONCILE" || canSelectReceipt && (method !== "TRANSFER_ADVANCE" || canSelectProject)) : [],
    max_outgoing_amount: canReadField(access, "amount") && canReadField(access, "unallocated_amount") ? context.max_outgoing_amount : null,
    adjustment: {
      ...projectFinancialResponse("receipt", adjustment),
      can_resolve: canResolve && canReadField(adjustmentAccess, "amount") && adjustment.can_resolve,
      target_amount: financeValue(adjustmentAccess, "amount", adjustment.target_amount),
      invoiced_amount: financeValue(adjustmentAccess, "amount", adjustment.invoiced_amount),
      received_amount: financeValue(adjustmentAccess, "amount", adjustment.received_amount),
      invoice_difference: financeValue(adjustmentAccess, "amount", adjustment.invoice_difference),
      receipt_difference: financeValue(adjustmentAccess, "amount", adjustment.receipt_difference),
      resolutions: adjustment.resolutions.map(row => ({
        ...row,
        method: financeValue(row.field_access, "resolution_method", row.method),
        amount: financeValue(row.field_access, "amount", row.amount),
        receipt_id: financeValue(row.field_access, "resolution_receipt", row.receipt_id),
        target_receipt_id: financeValue(row.field_access, "resolution_target_project", row.target_receipt_id),
        reference: financeValue(row.field_access, "resolution_reference", row.reference),
        reason: financeValue(row.field_access, "resolution_reason", row.reason),
        evidence_url: canOpenOriginal(row.field_access, "resolution_evidence_url") ? row.evidence_url : null,
        actor_id: null,
      })),
    },
    receipts: canSelectReceipt ? context.receipts.filter(option => option.id != null && canEditField(option.field_access, "resolution_receipt") && ["reference", "amount", "unallocated_amount"].every(key => option.field_access?.[key]?.read === "full")) : [],
    receipt_count: canSelectReceipt ? context.receipt_count : 0,
    transfer_projects: canSelectProject ? context.transfer_projects : [],
    transfer_project_count: canSelectProject ? context.transfer_project_count : 0,
  };
}

export type FinancialResolutionContext = ReturnType<typeof projectResolutionContext>;
