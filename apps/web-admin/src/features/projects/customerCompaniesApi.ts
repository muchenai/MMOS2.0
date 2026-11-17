import { erpApi } from "../../shared/api/client";
import { result, type Query, type Schema } from "./api";

export const customerCompaniesApi = {
  list: (customer_id: number, query: Query, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/customer-companies", { params: { query: { customer_id, ...query } }, signal })),
  options: (customer_id: number, query: Partial<Query> & { application_id?: number; project_id?: number; for_application?: boolean }, signal?: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/customer-company-options", { params: { query: { customer_id, ...query } }, signal })),
  create: (body: Schema["CustomerCompanyCreate"]) => result(erpApi.POST("/api/v1/annotation-projects/customer-companies", { body })),
  update: (company_id: number, body: Schema["CustomerCompanyUpdate"]) => result(erpApi.PATCH("/api/v1/annotation-projects/customer-companies/{company_id}", { params: { path: { company_id } }, body })),
  remove: (company_id: number, version: number) => result(erpApi.DELETE("/api/v1/annotation-projects/customer-companies/{company_id}", { params: { path: { company_id } }, body: { version } })),
  project: (project_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/company", { params: { path: { project_id } }, signal })),
  correctProject: (project_id: number, body: Schema["ProjectCompanyUpdate"]) => result(erpApi.PATCH("/api/v1/annotation-projects/projects/{project_id}/company", { params: { path: { project_id } }, body })),
  retrySync: (company_id: number) => result(erpApi.POST("/api/v1/annotation-projects/customer-companies/{company_id}/sync/retry", { params: { path: { company_id } } })),
};
