import { financialResponse } from "../../shared/finance/fieldAccess";
import type { paths } from "@mmos/api-client";
import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";

export type FinanceApprovalRecord = Schema["FinanceApprovalRecordOut"];
export type FinanceApprovalDetail = Schema["FinanceApprovalDetailOut"];
export type FinanceApprovalQuery = NonNullable<paths["/api/v1/integrations/finance-approvals"]["get"]["parameters"]["query"]>;
export type FinanceApprovalSummary = Schema["FinanceApprovalPaymentSummary"];
export type FinanceApprovalSummaryQuery = NonNullable<paths["/api/v1/integrations/finance-approvals/summary"]["get"]["parameters"]["query"]>;
export const financeApprovalApi = {
  list: (query: FinanceApprovalQuery, signal: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/integrations/finance-approvals", { params: { query }, signal })), "finance_approval"),
  // Totals do not trigger the page denial; a withheld figure comes back as null.
  summary: (query: FinanceApprovalSummaryQuery, signal: AbortSignal) => result(erpApi.GET("/api/v1/integrations/finance-approvals/summary", { params: { query }, signal }), false),
  detail: (record_id: number, signal: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/integrations/finance-approvals/{record_id}", { params: { path: { record_id } }, signal })), "finance_approval"),
  download: (record_id: number, attachment_index: number) => result(erpApi.GET("/api/v1/integrations/finance-approvals/{record_id}/attachments/{attachment_index}", { params: { path: { record_id, attachment_index } }, parseAs: "blob" })),
  retry: (record_id: number, version: number, idempotency_key: string) => financialResponse(result(erpApi.POST("/api/v1/integrations/finance-approvals/{record_id}/retry", { params: { path: { record_id } }, body: { version, idempotency_key } })), "finance_approval"),
};
