import type { PreviewRead } from "./types";
import { fullFinanceAccess } from "../../../../apps/web-admin/src/test/financeFixtures";

export const previewFinanceResponses: Record<string, unknown> = {
  "/api/v1/annotation-projects/customers": { count: 1, items: [{ created_at: "2026-11-01T09:00:00+08:00", version: 1, sync_error: "", sync_status: "SUCCEEDED", customer_id: 1, customer_code: "SYNTH-C001", customer_name: "合成客户", customer_full_name: "", taxpayer_id: "", payment_terms_days: null, project_prefix: "SYNTH", requires_quotation_signing: true, status: "ACTIVE" }] } satisfies PreviewRead<"/api/v1/annotation-projects/customers">,
  "/api/v1/annotation-projects/finance/invoice-matters": { count: 0, items: [] } satisfies PreviewRead<"/api/v1/annotation-projects/finance/invoice-matters">,
  "/api/v1/annotation-projects/settlement/invoices": { count: 1, items: [{ id: 2, can_record_receipt: true, can_view_receipts: true, field_access: fullFinanceAccess("invoice"), project_id: 12, project_name: "合成财务项目", invoice_no: "SYNTH-INV-002", issued_on: "2026-10-20", amount: "12345.67", currency: "CNY", status: "POSTED", evidence_url: "https://example.com/synthetic-evidence", reason: "", reversal_evidence_url: "", version: 1, can_reverse: false, allocations: [] }] } satisfies PreviewRead<"/api/v1/annotation-projects/settlement/invoices">,
  "/api/v1/annotation-projects/settlement/receipts": { count: 1, items: [{ id: 3, field_access: fullFinanceAccess("receipt"), project_id: 12, project_name: "合成财务项目", reference: "SYNTH-RCP-003", source_kind: "BANK_RECEIPT", received_on: "2026-10-20", amount: "12345.67", currency: "CNY", unallocated_amount: "12345.67", status: "POSTED", evidence_url: "https://example.com/synthetic-evidence", reason: "", reversal_evidence_url: "", version: 1, can_reverse: false, can_allocate: false, allocations: [] }] } satisfies PreviewRead<"/api/v1/annotation-projects/settlement/receipts">,
  "/api/v1/annotation-projects/settlement/receivables": { count: 0, items: [] },
  "/api/v1/annotation-projects/billing-requests": { count: 0, items: [] },
  "/api/v1/annotation-projects/acceptances": { count: 0, items: [], summary: {} } satisfies PreviewRead<"/api/v1/annotation-projects/acceptances">,
  "/api/v1/annotation-projects/acceptances/project-options": { count: 0, items: [] },
};
