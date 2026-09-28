import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";

export type Change = Schema["AuthorizationChange"];
export type State = Schema["AuthorizationState"];
export type Scope = Schema["AuthorizationScopeInput"];
export type Operation = Schema["AuthorizationOperation"];
export const permissionApi = {
  state: (signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/state", { signal })),
  legacy: (search: string, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/legacy", { params: { query: { search, offset, limit: 50 } }, signal })),
  events: (search: string, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/events", { params: { query: { search, offset, limit: 50 } }, signal })),
  people: (search: string, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/people-options", { params: { query: { search, offset, limit: 50 } }, signal })),
  preview: (body: Change) => result(erpApi.POST("/api/v1/iam/authorization/preview", { body })),
  save: (body: Schema["AuthorizationSave"]) => result(erpApi.POST("/api/v1/iam/authorization/save", { body })),
  explain: (person_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/iam/authorization/people/{person_id}", { params: { path: { person_id } }, signal })),
};

export const scopeLabels: Record<string, string> = { self: "本人 / 本人负责", department: "本部门", department_tree: "本部门及下级", departments: "指定部门", people: "指定人员", all: "全部" };
