import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";
import { projectResolutionContext } from "./resolutionContext";

export const amendmentApi = {
  context: (project_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/quotation-amendment-context", { params: { path: { project_id } }, signal })),
  candidates: (project_id: number, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/quotation-history-candidates", { params: { path: { project_id }, query: { offset, limit: 20 } }, signal })),
  preview: (project_id: number, body: Schema["QuotationAmendmentPreviewInput"]) => result(erpApi.POST("/api/v1/annotation-projects/projects/{project_id}/quotation-amendments/preview", { params: { path: { project_id } }, body })),
  submit: (project_id: number, body: Schema["QuotationAmendmentSubmit"]) => result(erpApi.POST("/api/v1/annotation-projects/projects/{project_id}/quotation-amendments", { params: { path: { project_id } }, body })),
  list: (project_id: number, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/quotation-amendments", { params: { path: { project_id }, query: { offset, limit: 20 } }, signal })),
  detail: (amendment_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/quotation-amendments/{amendment_id}", { params: { path: { amendment_id } }, signal })),
  review: (amendment_id: number, body: Schema["QuotationAmendmentReview"]) => result(erpApi.POST("/api/v1/annotation-projects/quotation-amendments/{amendment_id}/review", { params: { path: { amendment_id } }, body })),
  withdraw: (amendment_id: number, body: Schema["QuotationAmendmentWithdraw"]) => result(erpApi.POST("/api/v1/annotation-projects/quotation-amendments/{amendment_id}/withdraw", { params: { path: { amendment_id } }, body })),
  adjustments: (project_id: number, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/quotation-adjustments", { params: { path: { project_id }, query: { offset, limit: 20 } }, signal })),
  resolutionContext: (adjustment_id: number, search: string, offset: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/quotation-adjustments/{adjustment_id}/resolution-context", { params: { path: { adjustment_id }, query: { search, offset, limit: 20 } }, signal })).then(projectResolutionContext),
  resolve: (adjustment_id: number, body: Schema["QuotationAdjustmentResolve"]) => result(erpApi.POST("/api/v1/annotation-projects/quotation-adjustments/{adjustment_id}/resolve", { params: { path: { adjustment_id } }, body })),
};
