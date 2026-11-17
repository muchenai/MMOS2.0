import type { Schema } from "../projects/api";
import { result } from "../projects/api";
import { erpApi } from "../../shared/api/client";
import { financialResponse } from "../../shared/finance/fieldAccess";

export type CashBalance = Schema["CashBalanceOut"];
export const cashBalanceApi = {
  historyBalance: (query: { date_from?: string; date_to?: string }, signal?: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/cash-balance/history", { params: { query }, signal })), "cash_balance"),
  openingHistory: (offset = 0, signal?: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/cash-balance/opening/history", { params: { query: { offset, limit: 20 } }, signal })), "cash_balance"),
  balance: (query: { date_from?: string; date_to?: string }, signal?: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/cash-balance", { params: { query }, signal })), "cash_balance"),
};
