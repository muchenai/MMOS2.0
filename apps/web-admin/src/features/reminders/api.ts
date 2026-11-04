import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";

export type ReminderStatus = "open" | "unread" | "resolved" | "all";
export const reminderApi = {
  count: (signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/reminders/unread-count", { signal }), false),
  list: (status: ReminderStatus, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/reminders", { params: { query: { status, offset, limit: 20 } }, signal }), false),
  read: (incident_id: number) => result(erpApi.POST("/api/v1/annotation-projects/reminders/{incident_id}/read", { params: { path: { incident_id } } }), false),
  readAll: () => result(erpApi.POST("/api/v1/annotation-projects/reminders/read-all"), false),
};
