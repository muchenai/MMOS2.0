import type { components } from "@enterprise-erp/api-client";
import { erpApi } from "../../shared/api/client";
import { result } from "../../shared/api/result";

export { ApiError, errorText, result } from "../../shared/api/result";

export type Schema = components["schemas"];
export type Capabilities = Schema["Capabilities"];
export type Project = Schema["ProjectOut"];
export type Query = { search: string; offset: number; limit: number };
export const api = {
  capabilities: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/capabilities", { signal })),
  projects: (query: Query, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/projects", {
        params: { query },
        signal,
      }),
    ),
  project: (project_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/projects/{project_id}", {
        params: { path: { project_id } },
        signal,
      }),
    ),
  history: (project_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/history", {
        params: { path: { project_id } },
        signal,
      }),
    ),
  create: (body: Schema["ProjectCreate"]) =>
    result(erpApi.POST("/api/v1/annotation-projects/projects", { body })),
  update: (project_id: number, body: Schema["ProjectUpdate"]) =>
    result(
      erpApi.PATCH("/api/v1/annotation-projects/projects/{project_id}", {
        params: { path: { project_id } },
        body,
      }),
    ),
  reassign: (project_id: number, body: Schema["ReassignInput"]) =>
    result(
      erpApi.POST(
        "/api/v1/annotation-projects/projects/{project_id}/reassign",
        { params: { path: { project_id } }, body },
      ),
    ),
  void: (project_id: number, body: Schema["VoidInput"]) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/projects/{project_id}/void", {
        params: { path: { project_id } },
        body,
      }),
    ),
  requirements: (query: Query, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/requirements", {
        params: { query },
        signal,
      }),
    ),
  availableRequirements: (query: Query, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/requirements/available", {
        params: { query },
        signal,
      }),
    ),
  requirement: (requirement_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/requirements/{requirement_id}", {
        params: { path: { requirement_id } },
        signal,
      }),
    ),
  saveRequirement: (
    body: Schema["RequirementInput"],
    current?: Schema["RequirementOut"],
  ) =>
    current
      ? result(
          erpApi.PATCH(
            "/api/v1/annotation-projects/requirements/{requirement_id}",
            {
              params: { path: { requirement_id: current.id } },
              body: { ...body, version: current.version },
            },
          ),
        )
      : result(
          erpApi.POST("/api/v1/annotation-projects/requirements", { body }),
        ),
  submitRequirement: (requirement_id: number, version: number) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/requirements/{requirement_id}/submit", {
        params: { path: { requirement_id } },
        body: { version },
      }),
    ),
  claimRequirement: (requirement_id: number, version: number, idempotency_key: string) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/requirements/{requirement_id}/claim", {
        params: { path: { requirement_id } },
        body: { version, idempotency_key },
      }),
    ),
  application: (application_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/applications/{application_id}", {
        params: { path: { application_id } },
        signal,
      }),
    ),
  updateApplication: (application_id: number, body: Schema["ApplicationUpdate"]) =>
    result(
      erpApi.PATCH("/api/v1/annotation-projects/applications/{application_id}", {
        params: { path: { application_id } },
        body,
      }),
    ),
  submitApplication: (application_id: number, version: number) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/applications/{application_id}/submit", {
        params: { path: { application_id } },
        body: { version },
      }),
    ),
  withdrawApplication: (application_id: number, version: number, reason: string) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/applications/{application_id}/withdraw", {
        params: { path: { application_id } },
        body: { version, reason },
      }),
    ),
  people: (query: Query, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/hr/people", { params: { query }, signal })),
  savePerson: (body: Schema["PersonInput"], person_id?: number) =>
    person_id
      ? result(
          erpApi.PATCH("/api/v1/hr/people/{person_id}", {
            params: { path: { person_id } },
            body,
          }),
        )
      : result(erpApi.POST("/api/v1/hr/people", { body })),
  customers: (query: Query, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/customers", {
        params: { query },
        signal,
      }),
    ),
  saveCustomer: (body: Schema["CustomerInput"], customer_id?: number) =>
    customer_id
      ? result(
          erpApi.PATCH("/api/v1/annotation-projects/customers/{customer_id}", {
            params: { path: { customer_id } },
            body,
          }),
        )
      : result(erpApi.POST("/api/v1/annotation-projects/customers", { body })),
  users: (query: Query, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/iam/user-options", { params: { query }, signal }),
    ),
  link: (body: Schema["PersonLinkInput"]) =>
    result(erpApi.POST("/api/v1/iam/person-links", { body })),
};
export type OptionKind =
  | "people"
  | "customers"
  | "parents"
  | "requirements"
  | "users"
  | "hrPeople";
export async function options(
  kind: OptionKind,
  query: Query,
  signal: AbortSignal,
): Promise<Schema["Options"]> {
  if (kind === "requirements") {
    const page = await api.requirements(query, signal);
    return {
      count: page.count,
      items: page.items.map((row) => ({ id: row.id, label: row.name })),
    };
  }
  if (kind === "hrPeople") {
    const page = await api.people(query, signal);
    return {
      count: page.count,
      items: page.items.map((row) => ({
        id: row.person_id,
        label: `${row.employee_no} · ${row.name}`,
      })),
    };
  }
  if (kind === "users") {
    const page = await api.users(query, signal);
    return {
      count: page.count,
      items: page.items.map((row) => ({
        id: row.user_id,
        label: `${row.employee_no} · ${row.display_name}${row.person_id ? "（已关联）" : ""}`,
      })),
    };
  }
  return result(
    erpApi.GET(`/api/v1/annotation-projects/options/${kind}`, {
      params: { query },
      signal,
    }),
  );
}
