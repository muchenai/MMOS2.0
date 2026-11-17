import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";
export const monthApi = {
  ensure: (body: Schema["AttendanceMonthEnsureInput"]) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/attendance/months", { body }),
    ),
  history: (month_id: number, offset: number, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/attendance/months/{month_id}/changes",
        {
          params: { path: { month_id }, query: { offset, limit: 20 } },
          signal,
        },
      ),
    ),
  capabilities: (signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/months/capabilities", {
        signal,
      }),
    ),
  owners: async (month: string, signal: AbortSignal) => {
    const read = (offset: number) =>
      result(
        erpApi.GET("/api/v1/annotation-projects/attendance/months/owners", {
          params: { query: { month, offset, limit: 100 } },
          signal,
        }),
      );
    const first = await read(0);
    const items = [...first.items];
    for (let offset = 100; offset < first.total; offset += 100) {
      const page = await read(offset);
      items.push(...page.items);
    }
    return { ...first, items };
  },
  targets: (owner_pm_id: number, month: string, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/months/targets", {
        params: { query: { owner_pm_id, month } },
        signal,
      }),
    ),
  months: (
    owner_pm_id: number,
    month: string,
    offset: number,
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/months", {
        params: { query: { owner_pm_id, month, offset, limit: 20 } },
        signal,
      }),
    ),
  effectiveTargets: (month_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/attendance/months/{month_id}/effective-targets", {params: {path: {month_id}}, signal})),
  effective: (
    month_id: number,
    offset: number,
    signal: AbortSignal,
    filters: { search: string; target_type: "" | "PROJECT" | "DEPARTMENT"; target_id?: number } = {
      search: "",
      target_type: "",
    },
  ) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/attendance/months/{month_id}/effective",
        {
          params: {
            path: { month_id },
            query: { offset, limit: 20, ...filters },
          },
          signal,
        },
      ),
    ),
  roster: (
    owner_pm_id: number,
    month: string,
    target_type: string,
    target_id: number,
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/months/roster", {
        params: { query: { owner_pm_id, month, target_type, target_id } },
        signal,
      }),
    ),
  summary: (
    month: string,
    offset: number,
    signal: AbortSignal,
    owner_pm_id?: number,
  ) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/months/summary", {
        params: { query: { month, owner_pm_id, offset, limit: 20 } },
        signal,
      }),
    ),
  scopes: (offset: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/scopes", {
        params: { query: { offset, limit: 20 } },
        signal,
      }),
    ),
  scopeOptions: (kind: string, search: string, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/scopes/options", {
        params: { query: { kind, search, offset: 0, limit: 50 } },
        signal,
      }),
    ),
  saveScope: (body: Schema["AttendanceScopeInput"]) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/attendance/scopes", { body }),
    ),
  updateScope: (scope_id: number, body: Schema["AttendanceScopeInput"]) =>
    result(
      erpApi.PUT("/api/v1/annotation-projects/attendance/scopes/{scope_id}", {
        params: { path: { scope_id } },
        body,
      }),
    ),
  duplicates: (month: string, offset: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/attendance/months/duplicates", {
        params: { query: { month, offset, limit: 20 } },
        signal,
      }),
    ),
  reconcile: (body: Schema["AttendanceDuplicateInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/months/duplicates/reconcile",
        { body },
      ),
    ),
  create: (body: Schema["AttendanceMonthCreateInput"]) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/attendance/month-changes", {
        body,
      }),
    ),
  change: (change_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/attendance/month-changes/{change_id}",
        { params: { path: { change_id } }, signal },
      ),
    ),
  preview: (change_id: number, body: Schema["AttendanceMonthVersionInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/month-changes/{change_id}/preview",
        { params: { path: { change_id } }, body },
      ),
    ),
  confirm: (change_id: number, body: Schema["AttendanceMonthConfirmInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/month-changes/{change_id}/confirm",
        { params: { path: { change_id } }, body },
      ),
    ),
  retry: (change_id: number, body: Schema["AttendanceMonthRetryInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/month-changes/{change_id}/retry",
        { params: { path: { change_id } }, body },
      ),
    ),
  cancel: (change_id: number, body: Schema["AttendanceMonthRetryInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/month-changes/{change_id}/cancel",
        { params: { path: { change_id } }, body },
      ),
    ),
  fill: (month_id: number, body: Schema["AttendanceMonthFillInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/months/{month_id}/fill",
        { params: { path: { month_id } }, body },
      ),
    ),
  edit: (effective_id: number, body: Schema["AttendanceMonthEditInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/month-effective/{effective_id}/edit",
        { params: { path: { effective_id } }, body },
      ),
    ),
  review: (change_id: number, body: Schema["AttendanceMonthReviewInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/attendance/month-changes/{change_id}/review",
        { params: { path: { change_id } }, body },
      ),
    ),
};
