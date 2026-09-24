import type { components } from "@enterprise-erp/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";

type Schema = components["schemas"];
export type Department = Schema["DepartmentOut"];
export type Position = Schema["PositionOut"];
export type AssignmentSummary = Schema["AssignmentSummaryPage"];
export type Preview = Schema["OrganizationImportPreview"];
export type Batch = Schema["OrganizationBatchDetail"];

export const organizationApi = {
  departments: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/organization/departments", { signal })),
  positions: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/organization/positions", { signal })),
  assignments: (signal: AbortSignal, department_id?: number, offset = 0) =>
    result(erpApi.GET("/api/v1/organization/assignments", {
      params: { query: { department_id, offset, limit: 50 } }, signal,
    })),
  createDepartment: (body: Schema["DepartmentCreate"]) =>
    result(erpApi.POST("/api/v1/organization/departments", { body })),
  updateDepartment: (department_id: number, body: Schema["DepartmentPatch"]) =>
    result(erpApi.PATCH("/api/v1/organization/departments/{department_id}", {
      params: { path: { department_id } }, body,
    })),
  createPosition: (body: Schema["PositionCreate"]) =>
    result(erpApi.POST("/api/v1/organization/positions", { body })),
  updatePosition: (position_id: number, body: Schema["PositionPatch"]) =>
    result(erpApi.PATCH("/api/v1/organization/positions/{position_id}", {
      params: { path: { position_id } }, body,
    })),
  previewImport: (company_roots: Record<string, number>) =>
    result(erpApi.POST("/api/v1/integrations/feishu/organization/import/preview", {
      body: { company_roots },
    })),
  executeImport: (batch_id: number, version: string) =>
    result(erpApi.POST("/api/v1/integrations/feishu/organization/import/execute", {
      body: { batch_id, version },
    })),
  cutover: (import_batch_id: number) =>
    result(erpApi.POST("/api/v1/integrations/feishu/organization/cutover", {
      body: { import_batch_id },
    })),
  previewPush: () =>
    result(erpApi.POST("/api/v1/integrations/feishu/organization/push/preview")),
  linkFeishuTitle: (position_id: number, job_title_id: string) =>
    result(erpApi.POST("/api/v1/integrations/feishu/organization/positions/{position_id}/feishu-title/link", {
      params: { path: { position_id } }, body: { job_title_id },
    })),
  confirmPush: (batch_id: number, version: string) =>
    result(erpApi.POST("/api/v1/integrations/feishu/organization/push/confirm", {
      body: { batch_id, version },
    })),
  batch: (batch_id: number, signal?: AbortSignal) =>
    result(erpApi.GET("/api/v1/integrations/feishu/organization/batches/{batch_id}", {
      params: { path: { batch_id } }, signal,
    })),
  retry: (batch_id: number) =>
    result(erpApi.POST("/api/v1/integrations/feishu/organization/batches/{batch_id}/retry", {
      params: { path: { batch_id } },
    })),
  reconcile: () =>
    result(erpApi.POST("/api/v1/integrations/feishu/organization/reconcile")),
  previewRepush: (batch_id: number) =>
    result(erpApi.POST("/api/v1/integrations/feishu/organization/reconcile/{batch_id}/repush/preview", {
      params: { path: { batch_id } },
    })),
};
