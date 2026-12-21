import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";

export const TODO_CHANGED = "erp:todos-changed";
export const refreshTodos = () => window.dispatchEvent(new Event(TODO_CHANGED));
export type TodoTab = "PENDING" | "HANDLED" | "INITIATED" | "TEAM_HANDLED";
export const todoApi = {
  reviewAmendment: (task_id: number, body: Schema["QuotationAmendmentReview"]) => result(erpApi.POST("/api/v1/approvals/todos/{task_id}/review", { params: { path: { task_id } }, body })),
  reviewQuotation: (task_id: number, body: Schema["QuotationReview"]) => result(erpApi.POST("/api/v1/approvals/todos/{task_id}/review", { params: { path: { task_id } }, body })),
  count: (signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/todos/count", { signal })),
  countSummary: (signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/todos/count-summary", { signal })),
  pendingInbox: (offset: number, limit: number, signal: AbortSignal, filters: { search?: string; task_type?: string } = {}) => {
    const query = {
      offset,
      limit,
      ...(filters.search ? { search: filters.search } : {}),
      ...(filters.task_type ? { task_type: filters.task_type } : {}),
    };
    return result(erpApi.GET("/api/v1/approvals/pending-inbox", { params: { query }, signal }));
  },
  list: (tab: TodoTab, offset: number, signal: AbortSignal, limit = 20, filters: { search?: string; task_type?: string; handler?:string; initiator?:string; result?:string; date_from?:string; date_to?:string } = {}) => {
    const {search,task_type,...history}=filters;
    const query = {
      ...history,
      tab,
      offset,
      limit,
      ...(search ? { search } : {}),
      ...(task_type ? { task_type } : {}),
    };
    return result(erpApi.GET("/api/v1/approvals/todos", { params: { query }, signal }));
  },
  detail: (task_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/todos/{task_id}", { params: { path: { task_id } }, signal })),
  review: (task_id: number, version: number, decision: "APPROVE" | "RETURN", reason: string, period: { period_start?: string | null; period_end?: string | null; idempotency_key?: string; edit_reason?: string; business_changes?: Record<string, unknown> } = {}) => result(erpApi.POST("/api/v1/approvals/todos/{task_id}/review", { params: { path: { task_id } }, body: { version, decision, reason, ...period } })),
};
