import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";
export type AcceptanceGroup = Schema["AcceptanceGroupOut"];
export const groupApi = {
  candidates: (query: { search?: string; customer_id?: number; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/acceptance-groups/candidates", { params: { query }, signal })),
  approve: (body: Schema["AcceptanceGroupApprove"]) => result(erpApi.POST("/api/v1/annotation-projects/acceptance-groups/approve", { body })),
  detail: (group_id: number, finance: boolean, signal: AbortSignal) => finance ? result(erpApi.GET("/api/v1/annotation-projects/finance-groups/{group_id}", { params: { path: { group_id } }, signal })) : result(erpApi.GET("/api/v1/annotation-projects/acceptance-groups/{group_id}", { params: { path: { group_id } }, signal })),
  retry: (group_id: number, idempotency_key: string) => result(erpApi.POST("/api/v1/annotation-projects/acceptance-groups/{group_id}/retry", { params: { path: { group_id } }, body: { idempotency_key } })),
  financeGroups: (query: { project_id?: number; search?: string; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/finance-groups", { params: { query }, signal })),
  completeZero: (group_id: number, reason: string) => result(erpApi.POST("/api/v1/annotation-projects/finance-groups/{group_id}/complete-zero", { params: { path: { group_id } }, body: { reason } })),
};
