import type { Schema } from "../projects/api";
import { result } from "../projects/api";
import { erpApi } from "../../shared/api/client";
import { financialResponse } from "../../shared/finance/fieldAccess";

export type CashBalance = Schema["CashBalanceOut"];
export type OpeningPreview = Schema["CashOpeningPreviewOut"];
export const cashBalanceApi = {
  openingHistory: (offset = 0, signal?: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/cash-balance/opening/history", { params: { query: { offset, limit: 20 } }, signal })), "cash_balance"),
  balance: (query: { date_from?: string; date_to?: string }, signal?: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/cash-balance", { params: { query }, signal })), "cash_balance"),
  previewOpening: (body: Schema["CashOpeningPreviewInput"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/cash-balance/opening/preview", { body })), "cash_balance"),
  confirmOpening: (body: Schema["CashOpeningConfirmInput"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/cash-balance/opening/confirm", { body })), "cash_balance"),
};
