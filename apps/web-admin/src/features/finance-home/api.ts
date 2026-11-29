import { erpApi } from "../../shared/api/client";
import { financialResponse } from "../../shared/finance/fieldAccess";
import { result } from "../projects/api";
import type { CashQuery } from "../operations/cashApi";

const base = "/api/v1/annotation-projects";
// Home figures are supplementary: each ledger page owns denial handling and permission refreshes.
export const financeHomeApi = {
  bankBalances: (signal: AbortSignal) => financialResponse(result(erpApi.GET(`${base}/bank-balances`, { params: { query: {} }, signal }), false), "bank"),
  cashOverview: (query: CashQuery, signal: AbortSignal) => financialResponse(result(erpApi.GET(`${base}/cash-overview`, { params: { query }, signal }), false), "cash_overview"),
  pendingMatters: (signal: AbortSignal) => financialResponse(result(erpApi.GET(`${base}/finance/invoice-matters`, { params: { query: { status: "PENDING", offset: 0, limit: 1 } }, signal }), false), "invoice"),
};
