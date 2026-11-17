import { erpApi } from "../../shared/api/client";
import { result, type Schema } from "../projects/api";
import { financialResponse } from "../../shared/finance/fieldAccess";
export type BillingApplication = Schema["BillingApplicationOut"];
export type BillingApplicationStatus = NonNullable<BillingApplication["status"]>;
export type BillingCandidate = Schema["BillingApplicationCandidateOut"];
export const billingApplicationApi = {
  candidates: (query: { search?: string; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/billing-applications/candidates", { params: { query }, signal })),
  list: (finance: boolean, query: { status?: BillingApplicationStatus; search?: string; offset: number; limit: number }, signal: AbortSignal) => finance
    ? financialResponse(result(erpApi.GET("/api/v1/annotation-projects/finance/billing-applications", { params: { query }, signal })), "invoice")
    : result(erpApi.GET("/api/v1/annotation-projects/billing-applications", { params: { query }, signal })),
  detail: (application_id: number, finance: boolean, signal: AbortSignal, projectId?: number) => projectId !== undefined
    ? result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/billing-applications/{application_id}", { params: { path: { project_id: projectId, application_id } }, signal }))
    : finance
    ? financialResponse(result(erpApi.GET("/api/v1/annotation-projects/finance/billing-applications/{application_id}", { params: { path: { application_id } }, signal })), "invoice")
    : result(erpApi.GET("/api/v1/annotation-projects/billing-applications/{application_id}", { params: { path: { application_id } }, signal })),
  companies: (application_id: number, query: { search?: string; offset: number; limit: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/finance/billing-applications/{application_id}/companies", { params: { path: { application_id }, query }, signal })),
  confirmCompany: (application_id: number, body: Schema["BillingApplicationCompanyConfirm"]) => result(erpApi.POST("/api/v1/annotation-projects/finance/billing-applications/{application_id}/confirm-company", { params: { path: { application_id } }, body })),
  create: (body: Schema["BillingApplicationCreate"]) => result(erpApi.POST("/api/v1/annotation-projects/billing-applications", { body })),
  completeZero: (application_id: number, body: Schema["BillingApplicationAction"]) => result(erpApi.POST("/api/v1/annotation-projects/finance/billing-applications/{application_id}/complete-zero", { params: { path: { application_id } }, body })),
  close: (application_id: number, finance: boolean, body: Schema["BillingApplicationAction"]) => finance
    ? result(erpApi.POST("/api/v1/annotation-projects/finance/billing-applications/{application_id}/return", { params: { path: { application_id } }, body }))
    : result(erpApi.POST("/api/v1/annotation-projects/billing-applications/{application_id}/cancel", { params: { path: { application_id } }, body })),
};
