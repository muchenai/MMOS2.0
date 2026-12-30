import { erpApi } from "../../shared/api/client";
import { result, type OptionKind, type Query, type Schema } from "./api";

export const customerContactsApi = {
  customerOptions: async (
    _kind: OptionKind,
    query: Query,
    signal: AbortSignal,
  ) => {
    const page = await result(
      erpApi.GET("/api/v1/annotation-projects/customers/summary-fields", {
        params: { query },
        signal,
      }),
    );
    return {
      count: page.count,
      items: page.items.map((customer) => ({
        id: customer.customer_id,
        label: `${customer.customer_code} · ${customer.customer_name}`,
      })),
    };
  },
  retryFinanceSync: (customer_id: number) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/customers/{customer_id}/sync/retry",
        { params: { path: { customer_id } } },
      ),
    ),
  capabilities: (signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/customer-contacts/capabilities", {
        signal,
      }),
    ),
  list: (customer_id: number, query: Query & { company_id?: number }, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/customer-contacts", {
        params: { query: { customer_id, ...query } },
        signal,
      }),
    ),
  create: (body: Schema["CustomerContactCreate"]) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/customer-contacts", { body }),
    ),
  update: (contact_id: number, body: Schema["CustomerContactUpdate"]) =>
    result(
      erpApi.PATCH(
        "/api/v1/annotation-projects/customer-contacts/{contact_id}",
        { params: { path: { contact_id } }, body },
      ),
    ),
  options: (
    customer_id: number,
    query: Query & { application_id?: number; project_id?: number; company_id: number },
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/customer-contact-options", {
        params: { query: { customer_id, ...query } },
        signal,
      }),
    ),
  projects: (contact_id: number, offset: number, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/customer-contacts/{contact_id}/projects",
        {
          params: { path: { contact_id }, query: { offset, limit: 20 } },
          signal,
        },
      ),
    ),
  customerProjects: (customer_id: number, query: Query & { company_id?: number }, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/customer-projects", {
        params: { query: { customer_id, ...query } },
        signal,
      }),
    ),
  visitLedger: (customer_id: number, company_id: number | undefined, offset: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/customer-visits", {
      params: { query: { customer_id, company_id, offset, limit: 20 } }, signal,
    })),
  visitContacts: (customer_id: number, company_id: number, query: Query, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/customer-visit-contact-options", {
      params: { query: { customer_id, company_id, ...query } }, signal,
    })),
  visits: (contact_id: number, query: Query, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/customer-contacts/{contact_id}/visits",
        { params: { path: { contact_id }, query }, signal },
      ),
    ),
  visitSummary: (contact_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/customer-contacts/{contact_id}/visit-summary",
        { params: { path: { contact_id } }, signal },
      ),
    ),
  createVisit: (
    contact_id: number, body: Schema["CustomerVisitCreate"],
    query?: { customer_id: number; company_id: number },
  ) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/customer-contacts/{contact_id}/visits",
        { params: { path: { contact_id }, query }, body },
      ),
    ),
  updateVisit: (visit_id: number, body: Schema["CustomerVisitUpdate"]) =>
    result(
      erpApi.PATCH("/api/v1/annotation-projects/customer-visits/{visit_id}", {
        params: { path: { visit_id } },
        body,
      }),
    ),
  visitHistory: (visit_id: number, offset: number, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/customer-visits/{visit_id}/history",
        {
          params: { path: { visit_id }, query: { offset, limit: 20 } },
          signal,
        },
      ),
    ),
  information: (project_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/projects/{project_id}/customer-information",
        { params: { path: { project_id } }, signal },
      ),
    ),
  saveInformation: (
    project_id: number,
    body: Schema["ProjectCustomerUpdate"],
  ) =>
    result(
      erpApi.PATCH(
        "/api/v1/annotation-projects/projects/{project_id}/customer-information",
        { params: { path: { project_id } }, body },
      ),
    ),
  informationHistory: (
    project_id: number,
    offset: number,
    signal: AbortSignal,
  ) =>
    result(
      erpApi.GET(
        "/api/v1/annotation-projects/projects/{project_id}/customer-information/history",
        {
          params: { path: { project_id }, query: { offset, limit: 20 } },
          signal,
        },
      ),
    ),
};
