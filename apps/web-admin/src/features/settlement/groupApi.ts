import { financialResponse } from "../../shared/finance/fieldAccess";
import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";
export type AcceptanceGroup = Schema["AcceptanceGroupOut"];
export const groupApi = {
  projectFinanceGroupDetail: (project_id: number, group_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/finance-groups/{group_id}", { params: { path: { project_id, group_id } }, signal })),
  candidates: (query: { search?: string; customer_id?: number; company_id?: number; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/acceptance-groups/candidates", { params: { query }, signal })),
  approve: (body: Schema["AcceptanceGroupApprove"]) => result(erpApi.POST("/api/v1/annotation-projects/acceptance-groups/approve", { body })),
  detail: (group_id: number, finance: boolean, signal: AbortSignal) => finance ? financialResponse(result(erpApi.GET("/api/v1/annotation-projects/finance-groups/{group_id}", { params: { path: { group_id } }, signal })), "invoice") : result(erpApi.GET("/api/v1/annotation-projects/acceptance-groups/{group_id}", { params: { path: { group_id } }, signal })),
  retry: (group_id: number, idempotency_key: string) => result(erpApi.POST("/api/v1/annotation-projects/acceptance-groups/{group_id}/retry", { params: { path: { group_id } }, body: { idempotency_key } })),
};
