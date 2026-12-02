import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";

export const TODO_CHANGED = "erp:todos-changed";
export const refreshTodos = () => window.dispatchEvent(new Event(TODO_CHANGED));
export type TodoTab = "PENDING" | "HANDLED" | "INITIATED";
export const todoApi = {
  reviewAmendment: (task_id: number, body: Schema["QuotationAmendmentReview"]) => result(erpApi.POST("/api/v1/approvals/todos/{task_id}/review", { params: { path: { task_id } }, body })),
  reviewQuotation: (task_id: number, body: Schema["QuotationReview"]) => result(erpApi.POST("/api/v1/approvals/todos/{task_id}/review", { params: { path: { task_id } }, body })),
  count: (signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/todos/count", { signal })),
  countSummary: (signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/todos/count-summary", { signal })),
  pendingInbox: (offset: number, limit: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/pending-inbox", { params: { query: { offset, limit } }, signal })),
  list: (tab: TodoTab, offset: number, signal: AbortSignal, limit = 20) => result(erpApi.GET("/api/v1/approvals/todos", { params: { query: { tab, offset, limit } }, signal })),
  detail: (task_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/todos/{task_id}", { params: { path: { task_id } }, signal })),
  review: (task_id: number, version: number, decision: "APPROVE" | "RETURN", reason: string, period: { period_start?: string | null; period_end?: string | null; idempotency_key?: string } = {}) => result(erpApi.POST("/api/v1/approvals/todos/{task_id}/review", { params: { path: { task_id } }, body: { version, decision, reason, ...period } })),
};
