import { erpApi } from "../../shared/api/client";
import { financialResponse } from "../../shared/finance/fieldAccess";
import { result, type Schema } from "../projects/api";

export const cashAdjustmentsApi = {
  refund: (entry_id: number, body: Schema["CashRefundInput"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/cash-journal/{entry_id}/refund", { params: { path: { entry_id } }, body })), "cash"),
  correct: (entry_id: number, body: Schema["CashCorrectionInput"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/cash-journal/{entry_id}/correct", { params: { path: { entry_id } }, body })), "cash"),
  previewReview: (entry_id: number, body: Schema["CashReviewPreviewInput"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/cash-journal/{entry_id}/review/preview", { params: { path: { entry_id } }, body })), "cash"),
  confirmReview: (entry_id: number, body: Schema["CashOpeningConfirmInput"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/cash-journal/{entry_id}/review/confirm", { params: { path: { entry_id } }, body })), "cash"),
  reconciliations: (offset = 0, signal?: AbortSignal) => financialResponse(result(erpApi.GET("/api/v1/annotation-projects/cash-balance/reconciliations", { params: { query: { offset, limit: 20 } }, signal })), "cash_balance"),
  reconcile: (body: Schema["CashReconciliationInput"]) => financialResponse(result(erpApi.POST("/api/v1/annotation-projects/cash-balance/reconciliations", { body })), "cash_balance"),
};
