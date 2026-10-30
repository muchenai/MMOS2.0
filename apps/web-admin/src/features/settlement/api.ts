import type { Schema } from "../projects/api";
import { result } from "../projects/api";
import { erpApi } from "../../shared/api/client";
export type Acceptance = Schema["AcceptanceOut"];
export type Invoice = Schema["SettlementInvoiceOut"];
export type Receipt = Schema["SettlementReceiptOut"];
export type Receivable = Schema["SettlementReceivableOut"];
export type ListQuery = { search?: string; project_id?: number; status?: Schema["AcceptanceStatus"]; stage?: "ALL" | "REVIEW" | "CHANGES" | "ACCEPTED"; offset: number; limit: number };
export const settlementApi = {
  acceptanceProjects: (query: { search?: string; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/acceptances/project-options", { params: { query }, signal })),
  acceptances: (query: ListQuery, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/acceptances", { params: { query }, signal })),
  acceptanceDetail: (acceptance_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/acceptances/{acceptance_id}", { params: { path: { acceptance_id } }, signal })),
  createAcceptance: (body: Schema["AcceptanceCreate"]) => result(erpApi.POST("/api/v1/annotation-projects/acceptances", { body })),
  updateAcceptance: (acceptance_id: number, body: Schema["AcceptanceUpdate"]) => result(erpApi.PATCH("/api/v1/annotation-projects/acceptances/{acceptance_id}", { params: { path: { acceptance_id } }, body })),
  submit: (acceptance_id: number, body: Schema["AcceptanceAction"]) => result(erpApi.POST("/api/v1/annotation-projects/acceptances/{acceptance_id}/submit", { params: { path: { acceptance_id } }, body })),
  review: (acceptance_id: number, body: Schema["AcceptanceReview"]) => result(erpApi.POST("/api/v1/annotation-projects/acceptances/{acceptance_id}/review", { params: { path: { acceptance_id } }, body })),
  confirm: (acceptance_id: number, body: Schema["AcceptanceConfirm"]) => result(erpApi.POST("/api/v1/annotation-projects/acceptances/{acceptance_id}/confirm", { params: { path: { acceptance_id } }, body })),
  void: (acceptance_id: number, body: Schema["AcceptanceVoid"]) => result(erpApi.POST("/api/v1/annotation-projects/acceptances/{acceptance_id}/void", { params: { path: { acceptance_id } }, body })),
  withdraw: (acceptance_id: number, body: Schema["AcceptanceAction"]) => result(erpApi.POST("/api/v1/annotation-projects/acceptances/{acceptance_id}/withdraw", { params: { path: { acceptance_id } }, body })),
  retryBilling: (acceptance_id: number, body: Schema["AcceptanceAction"]) => result(erpApi.POST("/api/v1/annotation-projects/acceptances/{acceptance_id}/retry-billing", { params: { path: { acceptance_id } }, body })),
  billingRequests: (query: { project_id?: number; billing_request_id?: number; search?: string; status?: "PENDING" | "COMPLETED"; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/billing-requests", { params: { query }, signal })),
  completeZero: (request_id: number, reason: string) => result(erpApi.POST("/api/v1/annotation-projects/billing-requests/{request_id}/complete-zero", { params: { path: { request_id } }, body: { reason } })),
  summary: (project_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/settlement-summary", { params: { path: { project_id } }, signal })),
  invoiceDetail: (invoice_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/settlement/invoices/{invoice_id}", { params: { path: { invoice_id } }, signal })),
  registerInvoiceReceipt: (invoice_id: number, body: Schema["InvoiceReceiptRegister"]) => result(erpApi.POST("/api/v1/annotation-projects/settlement/invoices/{invoice_id}/receipts", { params: { path: { invoice_id } }, body })),
  receiptDetail: (receipt_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/settlement/receipts/{receipt_id}", { params: { path: { receipt_id } }, signal })),
  invoices: (query: ListQuery, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/settlement/invoices", { params: { query }, signal })),
  receipts: (query: ListQuery, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/settlement/receipts", { params: { query }, signal })),
  receivables: (query: ListQuery & { outstanding_only?: boolean }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/settlement/receivables", { params: { query }, signal })),
  invoiceOptions: (query: ListQuery & { project_id: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/settlement/invoice-options", { params: { query }, signal })),
  allocationOptions: (query: ListQuery & { project_id: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/settlement/allocation-options", { params: { query }, signal })),
  createInvoice: (body: Schema["SettlementInvoiceCreate"]) => result(erpApi.POST("/api/v1/annotation-projects/settlement/invoices", { body })),
  createReceipt: (body: Schema["SettlementReceiptCreate"]) => result(erpApi.POST("/api/v1/annotation-projects/settlement/receipts", { body })),
  allocate: (receipt_id: number, body: Schema["SettlementAllocate"]) => result(erpApi.POST("/api/v1/annotation-projects/settlement/receipts/{receipt_id}/allocate", { params: { path: { receipt_id } }, body })),
  reverseInvoice: (invoice_id: number, body: Schema["SettlementReverse"]) => result(erpApi.POST("/api/v1/annotation-projects/settlement/invoices/{invoice_id}/reverse", { params: { path: { invoice_id } }, body })),
  reverseReceipt: (receipt_id: number, body: Schema["SettlementReverse"]) => result(erpApi.POST("/api/v1/annotation-projects/settlement/receipts/{receipt_id}/reverse", { params: { path: { receipt_id } }, body })),
  reverseAllocation: (allocation_id: number, body: Schema["SettlementReverse"]) => result(erpApi.POST("/api/v1/annotation-projects/settlement/allocations/{allocation_id}/reverse", { params: { path: { allocation_id } }, body })),
};
