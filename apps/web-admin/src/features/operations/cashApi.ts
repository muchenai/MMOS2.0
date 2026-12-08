import { financialResponse } from "../../shared/finance/fieldAccess";
import type { Schema } from "../projects/api";
import { result } from "../projects/api";
import { erpApi } from "../../shared/api/client";

export type CashEntry = Schema["CashEntryOut"];
export type CashTarget = Schema["CashTargetOut"];
export type CashOverviewData = Schema["CashOverviewOut"];
export type CashJournalSummary = Schema["CashJournalSummary"];
export type CashQuery = { bank_id?: number; bank_account_id?: number; date_from?: string; date_to?: string; payer?: string; grain?: "day" | "month" };
export type CashEntriesQuery = Omit<CashQuery, "grain"> & { direction?: "all" | "income" | "expense" | "net"; category?: string; effective_only?: boolean; unallocated_only?: boolean; unassigned?: boolean; legacy_funds_kind?: "UNASSIGNED" | "CASH" | "PLATFORM"; inclusion_state?: "PENDING_REVIEW" | "POSTED" | "EXCLUDED"; offset?: number; limit?: number };
const base = "/api/v1/annotation-projects";
export const cashApi = {
  overview: (query: CashQuery, signal?: AbortSignal) => financialResponse(result(erpApi.GET(`${base}/cash-overview`, { params: { query }, signal })), "cash_overview"),
  // Supplementary to-do totals: the journal page owns denial handling and permission refreshes.
  summary: (signal?: AbortSignal) => result(erpApi.GET(`${base}/cash-journal/summary`, { signal }), false),
  entries: (query: CashEntriesQuery, signal?: AbortSignal) => financialResponse(result(erpApi.GET(`${base}/cash-journal`, { params: { query }, signal })), "cash"),
  detail: (entry_id: number, signal?: AbortSignal) => financialResponse(result(erpApi.GET(`${base}/cash-journal/{entry_id}`, { params: { path: { entry_id } }, signal })), "cash"),
  targets: (query: { direction: "income" | "expense"; search?: string; offset: number; limit: number }, signal?: AbortSignal) => financialResponse(result(erpApi.GET(`${base}/cash-journal/targets`, { params: { query }, signal })), "cash"),
  create: (body: Schema["CashEntryCreate"]) => financialResponse(result(erpApi.POST(`${base}/cash-journal`, { body })), "cash"),
  change: (entry_id: number, allocation_id: string, body: Schema["CashAllocationChange"]) => financialResponse(result(erpApi.PATCH(`${base}/cash-journal/{entry_id}/allocations/{allocation_id}`, { params: { path: { entry_id, allocation_id } }, body })), "cash"),
  unlink: (entry_id: number, allocation_id: string, body: Schema["CashAllocationUnlink"]) => financialResponse(result(erpApi.POST(`${base}/cash-journal/{entry_id}/allocations/{allocation_id}/unlink`, { params: { path: { entry_id, allocation_id } }, body })), "cash"),
  append: (entry_id: number, body: Schema["CashAllocationAppend"]) => financialResponse(result(erpApi.POST(`${base}/cash-journal/{entry_id}/allocations`, { params: { path: { entry_id } }, body })), "cash"),
};
