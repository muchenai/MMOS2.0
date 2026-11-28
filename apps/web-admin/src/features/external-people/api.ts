import type { paths } from "@mmos/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";

type Query = { search: string; current_only?: boolean; project_id?: number; offset: number; limit: number };
type VerifyInput = paths["/api/v1/annotation-projects/external-people/{subject_id}/verify"]["post"]["requestBody"]["content"]["application/json"];
type LinkInput = paths["/api/v1/annotation-projects/external-people/{subject_id}/link"]["post"]["requestBody"]["content"]["application/json"];
type SplitInput = paths["/api/v1/annotation-projects/external-people/{subject_id}/split"]["post"]["requestBody"]["content"]["application/json"];
export const externalPeopleApi = {
  resolveProjectConflict: (subject_id: number, body: { version: number; project_id: number; reason: string }) => result(erpApi.POST('/api/v1/annotation-projects/external-people/{subject_id}/project-conflict', { params: { path: { subject_id } }, body })),
  reconcileCapabilities: (project_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/external-people/reconcile-capabilities", { params: { path: { project_id } }, signal })),
  reconcile: (project_id: number, body: { apply: boolean; preview_token?: string }) => result(erpApi.POST("/api/v1/annotation-projects/projects/{project_id}/external-people/reconcile", { params: { path: { project_id } }, body })),
  list: (query: Query, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/external-people", { params: { query }, signal })),
  detail: (subject_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/external-people/{subject_id}", { params: { path: { subject_id } }, signal })),
  facts: (subject_id: number, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/external-people/{subject_id}/facts", { params: { path: { subject_id }, query: { offset, limit: 20 } }, signal })),
  verify: (subject_id: number, body: VerifyInput) => result(erpApi.POST("/api/v1/annotation-projects/external-people/{subject_id}/verify", { params: { path: { subject_id } }, body })),
  link: (subject_id: number, body: LinkInput) => result(erpApi.POST("/api/v1/annotation-projects/external-people/{subject_id}/link", { params: { path: { subject_id } }, body })),
  split: (subject_id: number, body: SplitInput) => result(erpApi.POST("/api/v1/annotation-projects/external-people/{subject_id}/split", { params: { path: { subject_id } }, body })),
};
export type ExternalPerson = Awaited<ReturnType<typeof externalPeopleApi.detail>>;
export type ExternalPersonRow = Awaited<ReturnType<typeof externalPeopleApi.list>>["items"][number];
