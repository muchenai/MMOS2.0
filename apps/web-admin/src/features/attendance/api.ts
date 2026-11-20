import type { MetricPersonScope } from "../output/api";
import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";
export type AttendanceWorkspaceQuery = {
  project_id?: number;
  month?: string;
  search?: string;
  read_status?: string;
  approval_status?: string;
  effective_status?: string;
  offset: number;
  limit: number;
};
export const attendanceApi = {
  batches: (offset: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/batches", {
        params: { query: { offset, limit: 20 } },
        signal,
      }),
    ),
  batch: (batch_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/batches/{batch_id}", {
        params: { path: { batch_id } },
        signal,
      }),
    ),
  batchRows: (
    batch_id: number,
    offset: number,
    errors_only: boolean,
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/attendance/batches/{batch_id}/rows",
        {
          params: {
            path: { batch_id },
            query: { offset, limit: 20, errors_only },
          },
          signal,
        },
      ),
    ),
  createBatch: (body: Schema["AttendanceBatchInput"]) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/attendance/batches", { body }),
    ),
  previewBatch: (
    batch_id: number,
    body: Omit<Schema["AttendanceBatchPreviewInput"], "refresh_source"> & { refresh_source?: boolean },
  ) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/batches/{batch_id}/preview",
        { params: { path: { batch_id } }, body: { refresh_source: false, ...body } },
      ),
    ),
  confirmBatch: (
    batch_id: number,
    body: Schema["AttendanceBatchConfirmInput"],
  ) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/batches/{batch_id}/confirm",
        { params: { path: { batch_id } }, body },
      ),
    ),
  workspace: (query: AttendanceWorkspaceQuery, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/submissions", {
        params: { query },
        signal,
      }),
    ),
  capabilities: (signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/capabilities", {
        signal,
      }),
    ),
  projects: (search: string, offset: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/projects", {
        params: { query: { search, offset, limit: 20 } },
        signal,
      }),
    ),
  roster: (project_id: number, month: string, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/attendance/projects/{project_id}/roster",
        { params: { path: { project_id }, query: { month } }, signal },
      ),
    ),
  effective: (
    project_id: number,
    month: string,
    offset: number,
    signal: AbortSignal,
    personScope?: MetricPersonScope,
  ) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/attendance/projects/{project_id}/effective",
        {
          params: { path: { project_id }, query: {
            month, offset, limit: 20, ...(personScope ? { person_scope: personScope } : {}),
          } },
          signal,
        },
      ),
    ),
  history: (
    project_id: number,
    month: string,
    offset: number,
    signal: AbortSignal,
    person_key = "",
  ) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/attendance/projects/{project_id}/history",
        {
          params: {
            path: { project_id },
            query: { month, offset, limit: 20, person_key },
          },
          signal,
        },
      ),
    ),
  detail: (submission_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/attendance/submissions/{submission_id}",
        { params: { path: { submission_id } }, signal },
      ),
    ),
  rows: (
    submission_id: number,
    offset: number,
    errors_only: boolean,
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/attendance/submissions/{submission_id}/rows",
        {
          params: {
            path: { submission_id },
            query: { offset, limit: 20, errors_only },
          },
          signal,
        },
      ),
    ),
  reviewRows: (
    submission_id: number,
    offset: number,
    errors_only: boolean,
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/attendance/review-requests/{submission_id}/rows",
        {
          params: {
            path: { submission_id },
            query: { offset, limit: 20, errors_only },
          },
          signal,
        },
      ),
    ),
  submit: (body: Schema["AttendanceInput"]) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/attendance/submissions", {
        body,
      }),
    ),
  edit: (row_id: number, body: Schema["AttendanceRowEditInput"]) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/attendance/rows/{row_id}/edit", {
        params: { path: { row_id } },
        body,
      }),
    ),
  review: (submission_id: number, body: Schema["AttendanceReviewInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/submissions/{submission_id}/review",
        { params: { path: { submission_id } }, body },
      ),
    ),
};
