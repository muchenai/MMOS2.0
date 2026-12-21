import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";

export type Change = Schema["AuthorizationChange"];
export type BatchChange = Schema["AuthorizationBatchChange"];
export type BatchSave = Schema["AuthorizationBatchSave"];
export type State = Schema["AuthorizationState"];
export type Scope = Schema["AuthorizationScopeInput"];
export type Operation = Schema["AuthorizationOperation"];

/** Output DTOs carry read-only metadata; writes allow only the input contract. */
export function changeInput(value: Change): Change {
  return {
    kind: value.kind, id: value.id, name: value.name, description: value.description,
    is_active: value.is_active, permission_codes: value.permission_codes, role_id: value.role_id,
    target_type: value.target_type, department_id: value.department_id, position_id: value.position_id,
    person_id: value.person_id, include_descendants: value.include_descendants,
    person_ids: value.person_ids, sync_existing_bindings: value.sync_existing_bindings,
    sync_scopes: value.sync_scopes?.map((scope) => ({ permission_code: scope.permission_code, scope: scope.scope, department_ids: scope.department_ids, person_ids: scope.person_ids })),
    sync_binding_ids: value.sync_binding_ids,
    scopes: value.scopes?.map((scope) => ({ permission_code: scope.permission_code, scope: scope.scope, department_ids: scope.department_ids, person_ids: scope.person_ids })),
    effect: value.effect, valid_from: value.valid_from, valid_until: value.valid_until, reason: value.reason,
  };
}
export const permissionApi = {
  diagnose: (body: Schema["PermissionDiagnosisInput"], signal: AbortSignal) => result(erpApi.POST("/api/v1/iam/authorization/diagnosis", { body, signal })),
  diagnosisOptions: (object_type: Schema["PermissionDiagnosisInput"]["object_type"], search: string, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/diagnosis/options", { params: { query: { object_type, search, offset, limit: 20 } }, signal })),
  state: (signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/state", { params: { query: { include_legacy: false, include_events: false } }, signal })),
  legacy: (search: string, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/legacy", { params: { query: { search, offset, limit: 50 } }, signal })),
  events: (search: string, offset: number, signal: AbortSignal, role_id?: number) => result(erpApi.GET("/api/v1/iam/authorization/events", { params: { query: { search, offset, limit: 50, ...(role_id !== undefined ? { role_id } : {}) } }, signal })),
  archives: (search: string, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/archives", { params: { query: { search, offset, limit: 50 } }, signal })),
  deletePreview: (body: Schema["AuthorizationDelete"]) => result(erpApi.POST("/api/v1/iam/authorization/delete-preview", { body })),
  deleteAuthorization: (body: Schema["AuthorizationDeleteSave"]) => result(erpApi.POST("/api/v1/iam/authorization/delete", { body })),
  people: (search: string, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/people-options", { params: { query: { search, offset, limit: 50 } }, signal })),
  preview: (body: Change) => result(erpApi.POST("/api/v1/iam/authorization/preview", { body: changeInput(body) })),
  save: (body: Schema["AuthorizationSave"]) => result(erpApi.POST("/api/v1/iam/authorization/save", { body: { ...changeInput(body), preview_token: body.preview_token } })),
  batchPreview: (body: BatchChange) => result(erpApi.POST("/api/v1/iam/authorization/batch-preview", { body: { reason: body.reason, items: body.items.map((item) => ({ ...changeInput({ ...item, reason: item.reason ?? body.reason }), reason: item.reason ?? "" })) } })),
  batchSave: (body: BatchSave) => result(erpApi.POST("/api/v1/iam/authorization/batch-save", { body: { reason: body.reason, preview_token: body.preview_token, items: body.items.map((item) => ({ ...changeInput({ ...item, reason: item.reason ?? body.reason }), reason: item.reason ?? "" })) } })),
  explain: (person_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/people/{person_id}", { params: { path: { person_id } }, signal })),
};

export const scopeLabels: Record<string, string> = { self: "本人 / 本人负责", assigned: "待我审批", department: "本部门", department_tree: "本部门及下级", departments: "指定部门", people: "指定人员", all: "全部" };
