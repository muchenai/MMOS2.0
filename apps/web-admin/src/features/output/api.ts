import type { Schema, Query } from "../projects/api";
import { result } from "../projects/api";
import { erpApi } from "../../shared/api/client";
export type OutputConfig = Schema["OutputConfigurationOut"];
export type WorkspaceQuery = {
  date_from?: string;
  date_to?: string;
  project_id?: number;
  search?: string;
  source_status?: string;
  sync_status?: string;
  offset: number;
  limit: number;
};
export const outputApi = {
  metricBasis: (project_id: number, body: Schema["OutputMetricBasisInput"]) => result(erpApi.PATCH("/api/v1/annotation-projects/projects/{project_id}/output-config/metric-basis", { params: { path: { project_id } }, body })),
  sourceOptions: (project_id: number, url: string) =>
    result(erpApi.POST("/api/v1/annotation-projects/projects/{project_id}/output-config/source-options", {
      params: { path: { project_id } }, body: { url },
    })),
  workspace: (query: WorkspaceQuery, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/output-workspace", {
        params: { query },
        signal,
      }),
    ),
  preview: (project_id: number, body: Schema["OutputConfigurationInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/projects/{project_id}/output-config/preview",
        { params: { path: { project_id } }, body },
      ),
    ),
  list: (query: Query & { state?: string }, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/output-sources", {
        params: { query },
        signal,
      }),
    ),
  config: (project_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/projects/{project_id}/output-config",
        { params: { path: { project_id } }, signal },
      ),
    ),
  save: (project_id: number, body: Schema["OutputConfigurationInput"]) =>
    result(
      erpApi.PUT(
        "/api/v1/annotation-projects/projects/{project_id}/output-config",
        { params: { path: { project_id } }, body },
      ),
    ),
  projects: (query: Query, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/output-projects", {
        params: { query },
        signal,
      }),
    ),
  project: (project_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/output-projects/{project_id}", {
        params: { path: { project_id } },
        signal,
      }),
    ),
  records: (project_id: number, query: FactQuery, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/projects/{project_id}/output-records",
        { params: { path: { project_id }, query }, signal },
      ),
    ),
  person: (
    project_id: number,
    person_key: string,
    query: FactQuery,
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/projects/{project_id}/output-people/{person_key}/records",
        { params: { path: { project_id, person_key }, query }, signal },
      ),
    ),
  summary: (
    project_id: number,
    query: { date_from?: string; date_to?: string },
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/projects/{project_id}/output-summary",
        { params: { path: { project_id }, query }, signal },
      ),
    ),
  jobs: (
    project_id: number,
    query: { offset: number; limit: number; status?: string },
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/projects/{project_id}/output-jobs",
        { params: { path: { project_id }, query }, signal },
      ),
    ),
  job: (job_id: number, offset: number, signal: AbortSignal, refreshOnDenied = true, category = "", field = "") =>
    result(
      erpApi.GET("/api/v1/annotation-projects/output-jobs/{job_id}", {
        params: { path: { job_id }, query: { offset, limit: 20, ...(category ? { category } : {}), ...(field ? { field } : {}) } },
        signal,
      }),
      refreshOnDenied,
    ),
  sync: (project_id: number, body: Schema["OutputSyncInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/projects/{project_id}/output-sync-requests",
        { params: { path: { project_id } }, body },
      ),
    ),
  notices: (offset: number, signal: AbortSignal, limit = 20) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/output-notices", {
        params: { query: { offset, limit } },
        signal,
      }),
    ),
  readNotice: (notice_id: number) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/output-notices/{notice_id}/read",
        { params: { path: { notice_id } } },
      ),
    ),
  upload: (project_id: number, file: File) => {
    const payload = new FormData();
    payload.append("file", file);
    payload.append("project_id", String(project_id));
    payload.append("purpose", "OUTPUT");
    return result(
      erpApi.POST("/api/v1/integrations/files", {
        body: { file: file.name, project_id, purpose: "OUTPUT" },
        bodySerializer: () => payload,
      }),
    );
  },
};

export const sourceStatus: Record<string, string> = {
  UNCONFIGURED: "未配置",
  CONFIGURED: "已校验",
  DISABLED: "已停用",
  NEEDS_VALIDATION: "待校验",
};

export type OutputFact = Schema["OutputFactOut"];
export type OutputJob = Schema["OutputJobOut"];
export type MetricPersonScope = "all" | "internal" | "external";

export type FactQuery = {
  person_scope?: MetricPersonScope;
  offset: number;
  limit: number;
  date_from?: string;
  date_to?: string;
  confirmation_status?: string;
  work_type?: string;
  logical_source_id?: string;
};
