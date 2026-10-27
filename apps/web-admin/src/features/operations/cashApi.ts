import type { Schema } from "../projects/api";
import { result } from "../projects/api";
import { erpApi } from "../../shared/api/client";

export type CashEntry = Schema["CashEntryOut"];
export type CashOverviewData = Schema["CashOverviewOut"];
export type CashQuery = { date_from?: string; date_to?: string; payer?: string; grain?: "day" | "month" };
export type CashEntriesQuery = Omit<CashQuery, "grain"> & { direction?: "all" | "income" | "expense" | "net"; category?: string; effective_only?: boolean; offset?: number; limit?: number };
const base = "/api/v1/annotation-projects";
export const cashApi = {
  overview: (query: CashQuery, signal?: AbortSignal) => result(erpApi.GET(`${base}/cash-overview`, { params: { query }, signal })),
  entries: (query: CashEntriesQuery, signal?: AbortSignal) => result(erpApi.GET(`${base}/cash-journal`, { params: { query }, signal })),
  detail: (entry_id: number, signal?: AbortSignal) => result(erpApi.GET(`${base}/cash-journal/{entry_id}`, { params: { path: { entry_id } }, signal })),
  create: (body: Schema["CashEntryCreate"]) => result(erpApi.POST(`${base}/cash-journal`, { body })),
  update: (entry_id: number, body: Schema["CashEntryUpdate"]) => result(erpApi.PATCH(`${base}/cash-journal/{entry_id}`, { params: { path: { entry_id } }, body })),
  void: (entry_id: number, body: Schema["CashEntryVoid"]) => result(erpApi.POST(`${base}/cash-journal/{entry_id}/void`, { params: { path: { entry_id } }, body })),
};
