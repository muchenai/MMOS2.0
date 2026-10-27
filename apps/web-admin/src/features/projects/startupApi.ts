import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "./api";

export const startupApi = {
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
  work: (offset = 0, signal?: AbortSignal, pendingStartup = false) => result(erpApi.GET(
    "/api/v1/annotation-projects/project-work-items",
    { params: { query: { offset, limit: 20, pending_startup: pendingStartup } }, signal },
  )),
};
