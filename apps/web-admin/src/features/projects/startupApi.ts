import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "./api";

export const startupApi = {
  saveDocuments: (projectId: number, body: Schema["StartupDocumentsInput"]) => result(erpApi.POST(
    "/api/v1/annotation-projects/projects/{project_id}/startup/documents",
    { params: { path: { project_id: projectId } }, body },
  )),
  detail: (projectId: number, signal?: AbortSignal) => result(erpApi.GET(
    "/api/v1/annotation-projects/projects/{project_id}/startup",
    { params: { path: { project_id: projectId } }, signal },
  )),
  submit: (projectId: number, body: Schema["StartupLinkInput"]) => result(erpApi.POST(
    "/api/v1/annotation-projects/projects/{project_id}/startup/links",
    { params: { path: { project_id: projectId } }, body },
  )),
  retry: (projectId: number) => result(erpApi.POST(
    "/api/v1/annotation-projects/projects/{project_id}/startup/retry",
    { params: { path: { project_id: projectId } } },
  )),
  work: (offset = 0, signal?: AbortSignal, pendingStartup = false, filters: { category?: "ALL" | "PROJECT" | "INVOICE_PENDING"; search?: string } = {}, limit = 20) => result(erpApi.GET(
    "/api/v1/annotation-projects/project-work-items",
    { params: { query: { offset, limit, pending_startup: pendingStartup, ...filters } }, signal },
  )),
};
