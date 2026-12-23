import type { Schema } from "../projects/api";
import { result } from "../projects/api";
import { erpApi } from "../../shared/api/client";

export type SourceOptions = Schema["OperatingSourceOptionsOut"];
export type OperatingSources = Schema["OperatingSourcesOut"];
export type ExternalRate = Schema["ExternalRateOut"];
export type MonthDays = Schema["MonthDaysOut"];
export type CalendarAnnualPreview = Schema["CalendarAnnualPreviewOut"];
export type CalendarStatutoryPaid = Schema["CalendarStatutoryPaidOut"] & {
  editable?: boolean;
  locked?: boolean;
  lock_reason?: string;
  stale?: boolean;
  recalculated_trial?: boolean;
};
export const sourceApi = {
  options: (signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/operating-sources/options", { signal })),
  get: (project_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/operating-sources/{project_id}", { params: { path: { project_id } }, signal })),
  rate: (project_id: number, body: Schema["ExternalRateInput"]) => result(erpApi.POST("/api/v1/annotation-projects/operating-sources/{project_id}/rates", { params: { path: { project_id } }, body })),
  monthDays: (project_id: number, body: Schema["MonthDaysInput"]) => result(erpApi.POST("/api/v1/annotation-projects/operating-sources/{project_id}/monthly-days", { params: { path: { project_id } }, body })),
  calendar: (query: { company_id: number; date_from: string; date_to: string }, signal?: AbortSignal) => result(erpApi.GET("/api/v1/organization/calendar-days", { params: { query }, signal })),
  saveDay: (body: Schema["CalendarDayInput"]) => result(erpApi.PUT("/api/v1/organization/calendar-days", { body })),
  saveDaysBatch: (body: Schema["CalendarDaysBatchInput"]) => result(erpApi.PUT("/api/v1/organization/calendar-days/batch", { body })),
  statutoryPaid: (query: { company_id: number; month: string }, signal?: AbortSignal) => result(erpApi.GET("/api/v1/organization/calendar-days/statutory-paid", { params: { query }, signal })) as Promise<CalendarStatutoryPaid>,
  saveStatutoryPaid: (body: Schema["CalendarStatutoryPaidInput"]) => result(erpApi.PUT("/api/v1/organization/calendar-days/statutory-paid", { body })) as Promise<CalendarStatutoryPaid>,
  previewCalendar: (body: Schema["CalendarAnnualPreviewInput"]) => result(erpApi.POST("/api/v1/organization/calendar-days/annual/preview", { body })),
  applyCalendar: (body: Schema["CalendarAnnualApplyInput"]) => result(erpApi.POST("/api/v1/organization/calendar-days/annual/apply", { body })),
  calendarPolicy: (company_id: number, signal?: AbortSignal) => result(erpApi.GET("/api/v1/organization/calendar-days/sync-policy", { params: { query: { company_id } }, signal })),
  saveCalendarPolicy: (body: Schema["CalendarSyncPolicyInput"]) => result(erpApi.PUT("/api/v1/organization/calendar-days/sync-policy", { body })),
};
