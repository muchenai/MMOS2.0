import type { ReactNode } from "react";
import { canReadField, financeFieldKey, type FieldAccessMap, type FinanceResource } from "../../shared/finance/fieldAccess";
import type { Invoice, Receipt } from "./api";

export type ReversalFact = { label: string; value: ReactNode };

/** A protected fact reads 无权限 exactly as the ledgers show it; an empty readable one reads —. */
export function reversalFact(resource: FinanceResource, access: FieldAccessMap | null | undefined, key: string, label: string, value: ReactNode): ReversalFact {
  const field = financeFieldKey(resource, key);
  if (field && !canReadField(access ?? undefined, field)) return { label, value: "无权限" };
  return { label, value: value === null || value === undefined || (typeof value === "string" && !value.trim()) ? "—" : value };
}

export function invoiceReversalFacts(invoice: Pick<Invoice, "field_access" | "invoice_no" | "issued_on" | "amount" | "project_name">): ReversalFact[] {
  const access = invoice.field_access as FieldAccessMap | null | undefined;
  return [
    reversalFact("invoice", access, "invoice_no", "发票号码", invoice.invoice_no),
    reversalFact("invoice", access, "issued_on", "开票日期", invoice.issued_on),
    reversalFact("invoice", access, "amount", "金额（元）", invoice.amount),
    reversalFact("invoice", access, "project_name", "项目", invoice.project_name),
  ];
}

export function allocationReversalFacts(line: Receipt["allocations"][number], receipt: Pick<Receipt, "field_access" | "reference">): ReversalFact[] {
  const access = line.field_access as FieldAccessMap | null | undefined;
  return [
    reversalFact("receipt", receipt.field_access as FieldAccessMap | null | undefined, "reference", "回款流水号", receipt.reference),
    reversalFact("receipt", access, "invoice_no", "发票号码", line.invoice_no),
    reversalFact("receipt", access, "batch_title", "批次", line.batch_title),
    reversalFact("receipt", access, "amount", "核销金额（元）", line.amount),
  ];
}
