import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";

export type ReminderStatus = "open" | "unread" | "resolved" | "all";
export type NotificationCategory = "all" | "project" | "output" | "operating" | "system" | "delegated";
export const reminderApi = {
  count: (signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/notifications/unread-count", { signal }), false),
  list: (status: ReminderStatus, offset: number, category: NotificationCategory, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/notifications", { params: { query: { status, offset, category, limit: 20 } }, signal }), false),
  read: (notification_id: string) => result(erpApi.POST("/api/v1/annotation-projects/notifications/{notification_id}/read", { params: { path: { notification_id } } }), false),
  readAll: (category: NotificationCategory = "all") => result(erpApi.POST("/api/v1/annotation-projects/notifications/read-all", category === "all" ? undefined : { params: { query: { category } } }), false),
};
