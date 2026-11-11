import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";
export type Policy = Schema["RoutingPolicyOut"];
export type Sources = Schema["RoutingSources"];
export const routingApi = {
 quotationPolicies: (signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/quotation-policies", { signal })),
 quotationPolicy: (kind: Schema["QuotationPolicyOut"]["kind"], signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/quotation-policies/{kind}", { params: { path: { kind } }, signal })),
 previewQuotationPolicy: (kind: Schema["QuotationPolicyOut"]["kind"], body: Schema["QuotationPolicyInput"]) => result(erpApi.POST("/api/v1/approvals/quotation-policies/{kind}/preview", { params: { path: { kind } }, body })),
 saveQuotationPolicy: (kind: Schema["QuotationPolicyOut"]["kind"], body: Schema["QuotationPolicySave"]) => result(erpApi.PUT("/api/v1/approvals/quotation-policies/{kind}", { params: { path: { kind } }, body })),
 policies: (signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/project-routing", { signal })),
 options: (kind: "person" | "department", search: string, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/approvals/project-routing/options", { params: { query: { kind, search, offset, limit: 50 } }, signal })),
 preview: (project_type: Policy["project_type"], body: Schema["RoutingPolicyInput"]) => result(erpApi.POST("/api/v1/approvals/project-routing/{project_type}/preview", { params: { path: { project_type } }, body })),
 save: (project_type: Policy["project_type"], body: Schema["RoutingPolicySave"]) => result(erpApi.PUT("/api/v1/approvals/project-routing/{project_type}", { params: { path: { project_type } }, body })),
 tasks: (offset: number, signal: AbortSignal, filters: { search: string; task_type: "" | "project_initiation_request" | "project_quote" | "quotation_amendment"; limit: number }) => result(erpApi.GET("/api/v1/approvals/project-routing-tasks", { params: { query: { offset, ...filters } }, signal })),
 previewReassignment: (task_id: number, body: Sources) => result(erpApi.POST("/api/v1/approvals/todos/{task_id}/reassignment/preview", { params: { path: { task_id } }, body })),
 reassign: (task_id: number, body: Schema["RoutingReassignmentSave"]) => result(erpApi.POST("/api/v1/approvals/todos/{task_id}/reassignment", { params: { path: { task_id } }, body })),
};

export function sources(body: Schema["RoutingPolicyInput"]): Sources { return { version: body.version, person_ids: body.person_ids, departments: body.departments, reason: body.reason }; }
