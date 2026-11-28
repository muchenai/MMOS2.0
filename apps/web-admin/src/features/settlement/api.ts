import { financialResponse } from "../../shared/finance/fieldAccess";
import type { Schema } from "../projects/api";
import { result } from "../projects/api";
import { erpApi } from "../../shared/api/client";
export type Acceptance = Schema["AcceptanceOut"];
export type Invoice = Schema["SettlementInvoiceOut"];
export type Receipt = Schema["SettlementReceiptOut"];
export type Receivable = Schema["SettlementReceivableOut"];
export type ReceiptStatus = "POSTED" | "REVERSED";
export type ListQuery ={ search?: string; project_id?: number; status?: Schema["AcceptanceStatus"]; stage?: "ALL" | "REVIEW" | "CHANGES" | "ACCEPTED"; offset: number; limit: number };
export const settlementApi = {
  projectInvoices: (project_id: number, query: { search?: string; status?: "PENDING" | "COMPLETED"; outstanding_only?: boolean; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/settlement/invoices", { params: { path: { project_id }, query }, signal })),
  projectInvoiceDetail: (project_id: number, invoice_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/settlement/invoices/{invoice_id}", { params: { path: { project_id, invoice_id } }, signal })),
  projectReceipts: (project_id: number, query: { search?: string; status?: "PENDING" | "COMPLETED"; outstanding_only?: boolean; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/settlement/receipts", { params: { path: { project_id }, query }, signal })),
  projectReceiptDetail: (project_id: number, receipt_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/settlement/receipts/{receipt_id}", { params: { path: { project_id, receipt_id } }, signal })),
  projectReceivables: (project_id: number, query: { search?: string; status?: "PENDING" | "COMPLETED"; outstanding_only?: boolean; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/settlement/receivables", { params: { path: { project_id }, query }, signal })),
  projectBillingRequests: (project_id: number, query: { search?: string; status?: "PENDING" | "COMPLETED"; outstanding_only?: boolean; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/billing-requests", { params: { path: { project_id }, query }, signal })),
  projectBillingRequestDetail: (project_id: number, request_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/billing-requests/{request_id}", { params: { path: { project_id, request_id } }, signal })),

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
  billingRequests: (query: { project_id?: number; billing_request_id?: number; search?: string; status?: "PENDING" | "COMPLETED"; offset: number; limit: number }, signal: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/billing-requests", { params: { query }, signal })), "invoice"),
  completeZero: (request_id: number, reason: string) => result(erpApi.POST("/api/v1/annotation-projects/billing-requests/{request_id}/complete-zero", { params: { path: { request_id } }, body: { reason } })),
  summary: (project_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/settlement-summary", { params: { path: { project_id } }, signal })),
  invoiceDetail: (invoice_id: number, signal: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/settlement/invoices/{invoice_id}", { params: { path: { invoice_id } }, signal })), "invoice"),
  registerInvoiceReceipt: (invoice_id: number, body: Schema["InvoiceReceiptRegister"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/settlement/invoices/{invoice_id}/receipts", { params: { path: { invoice_id } }, body })), "invoice"),
  receiptDetail: (receipt_id: number, signal: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/settlement/receipts/{receipt_id}", { params: { path: { receipt_id } }, signal })), "receipt"),
  invoices: (query: ListQuery & { project_search?: string }, signal: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/settlement/invoices", { params: { query }, signal })), "invoice"),
  receipts: (query: Omit<ListQuery, "status"> & { project_search?: string; status?: ReceiptStatus }, signal: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/settlement/receipts", { params: { query }, signal })), "receipt"),
  receivables: (query: ListQuery & { outstanding_only?: boolean; project_search?: string }, signal: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/settlement/receivables", { params: { query }, signal })), "receivable"),
  invoiceOptions: (query: ListQuery & { project_id: number }, signal: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/settlement/invoice-options", { params: { query }, signal })), "invoice"),
  allocationOptions: (query: ListQuery & { project_id: number }, signal: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/settlement/allocation-options", { params: { query }, signal })), "receivable"),
  createInvoice: (body: Schema["SettlementInvoiceCreate"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/settlement/invoices", { body })), "invoice"),
  createReceipt: (body: Schema["SettlementReceiptCreate"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/settlement/receipts", { body })), "receipt"),
  allocate: (receipt_id: number, body: Schema["SettlementAllocate"]) => result(erpApi.POST("/api/v1/annotation-projects/settlement/receipts/{receipt_id}/allocate", { params: { path: { receipt_id } }, body })),
  reverseInvoice: (invoice_id: number, body: Schema["SettlementReverse"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/settlement/invoices/{invoice_id}/reverse", { params: { path: { invoice_id } }, body })), "invoice"),
  reverseReceipt: (receipt_id: number, body: Schema["SettlementReverse"]) => result(erpApi.POST("/api/v1/annotation-projects/settlement/receipts/{receipt_id}/reverse", { params: { path: { receipt_id } }, body })),
  reverseAllocation: (allocation_id: number, body: Schema["SettlementReverse"]) => result(erpApi.POST("/api/v1/annotation-projects/settlement/allocations/{allocation_id}/reverse", { params: { path: { allocation_id } }, body })),
};
