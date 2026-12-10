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
  work: (
    offset = 0,
    signal?: AbortSignal,
    pendingStartup = false,
    filters: {
      category?: "ALL" | "PROJECT" | "PROJECT_PENDING" | "INVOICE_PENDING";
      search?: string;
      kind?: string;
      exclude_acceptance_task?: boolean;
    } = {},
    limit = 20,
  ) => {
    const query = {
      offset,
      limit,
      pending_startup: pendingStartup,
      ...(filters.category !== undefined ? { category: filters.category } : {}),
      ...(filters.search !== undefined ? { search: filters.search } : {}),
      ...(filters.kind ? { kind: filters.kind } : {}),
      ...(filters.exclude_acceptance_task ? { exclude_acceptance_task: true } : {}),
    };
    return result(erpApi.GET(
      "/api/v1/annotation-projects/project-work-items",
      { params: { query }, signal },
    ));
  },
};
