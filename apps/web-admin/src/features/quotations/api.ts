import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";

export type Quote = Schema["QuotationOut"];
export type QuoteStage = "ALL" | "ACTIONABLE" | "SUBMITTED" | "SUCCEEDED";
export const quotationApi = {
  confirmSigning: (quote_id: number, body: Schema["QuotationSigningConfirm"]) => result(erpApi.POST("/api/v1/annotation-projects/quotations/{quote_id}/signing", { params: { path: { quote_id } }, body })),
  list: (search: string, stage: QuoteStage, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/quotations", { params: { query: { search, ...(stage === "ALL" ? {} : { stage }), offset, limit: 20 } }, signal })),
  context: (project_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/quotation-context", { params: { path: { project_id } }, signal })),
  detail: (quote_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/quotations/{quote_id}", { params: { path: { quote_id } }, signal })),
  create: (body: Schema["QuotationCreate"]) => result(erpApi.POST("/api/v1/annotation-projects/quotations", { body })),
  update: (quote_id: number, body: Schema["QuotationUpdate"]) => result(erpApi.PATCH("/api/v1/annotation-projects/quotations/{quote_id}", { params: { path: { quote_id } }, body })),
  submit: (quote_id: number, version: number, idempotency_key: string, signing: Partial<Schema["QuotationSubmit"]> = {}) => result(erpApi.POST("/api/v1/annotation-projects/quotations/{quote_id}/submit", { params: { path: { quote_id } }, body: { ...signing, version, idempotency_key } })),
  review: (quote_id: number, body: Schema["QuotationReview"]) => result(erpApi.POST("/api/v1/annotation-projects/quotations/{quote_id}/review", { params: { path: { quote_id } }, body })),
};
