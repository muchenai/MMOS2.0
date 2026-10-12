import type { components, paths } from "@mmos/api-client";
import { erpApi } from "../../shared/api/client";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

export type Schema = components["schemas"];
type DepartmentOptionsQuery = NonNullable<paths["/api/v1/organization/department-options"]["get"]["parameters"]["query"]>;
export type Capabilities = Schema["Capabilities"];
export type Project = Schema["ProjectOut"];
export type Query = { search: string; offset: number; limit: number };
export type ProjectQuery = Query & {
  pending_acceptance?: boolean;
  invoice_status?: "UNINVOICED" | "PARTIAL" | "INVOICED";
  receipt_status?: "UNPAID" | "PARTIAL" | "PAID";
  overdue_only?: boolean;
  status?: Schema["ProjectStatus"];
  stage?: "TRIAL" | "QUOTING" | "OPERATING" | "ACCEPTING";
  customer_id?: number;
  pm_id?: number;
  risk_level?: string;
  confidentiality_level?: string;
  date_from?: string;
  date_to?: string;
};
export type ProjectFilterKind = "customer" | "pm" | "risk" | "security";
export type RequirementQuery = Query & {
  status?: "DRAFT" | "INCOMPLETE" | "AVAILABLE" | "CLAIMED" | "OFFLINE";
};
export type ApplicationStage = "ACTIONABLE" | "PENDING" | "APPROVED";
export type ApplicationQuery = Query & { stage?: ApplicationStage; pm_id?: number };
export class ApiError extends Error {
  status: number;
  constructor(status: number, detail: unknown) {
    super(
      status === 409
        ? `数据已更新，请刷新后重新编辑；请求也可能存在内容冲突。${errorText(detail)}`
        : errorText(detail),
    );
    this.status = status;
  }
}
export function errorText(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((item: unknown) => {
        if (
          item &&
          typeof item === "object" &&
          "msg" in item &&
          typeof item.msg === "string"
        )
          return `字段校验未通过：${item.msg}`;
        return "字段校验未通过";
      })
      .join("；");
  return "请求未完成，请检查网络后重试。";
}
export async function result<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
  refreshOnDenied = true,
): Promise<T> {
  const { data, error, response } = await promise;
  if (!response.ok || data === undefined) {
    const failure = new ApiError(
      response.status,
      error && typeof error === "object" && "detail" in error
        ? error.detail
        : undefined,
    );
    // Let all co-settled reads/mutations handle their own rejection first.
    // This app-wide notification remains useful even if its initiating view unmounts.
    if (refreshOnDenied && response.status === 403)
      window.setTimeout(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)), 0);
    throw failure;
  }
  return data;
}
export const api = {
  projectPersonnel: (project_id: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/personnel", {
      params: { path: { project_id } }, signal,
    })),
  projectPeople: (project_id: number, query: Query, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/people-options", {
      params: { path: { project_id }, query }, signal,
    })),
  applicationSummary: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/applications/summary", { signal })),
  trialSummary: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/trials/summary", { signal })),
  applicationPeople: (applicationId: number, query: Query, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/applications/{application_id}/people-options", {
      params: { path: { application_id: applicationId }, query }, signal,
    })),
  capabilities: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/capabilities", { signal }), false),
  projects: (query: ProjectQuery, signal: AbortSignal) =>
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
  requirements: (query: RequirementQuery, signal: AbortSignal) =>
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
  unpublishRequirement: (requirement_id: number, version: number, reason: string) =>
    result(erpApi.POST("/api/v1/annotation-projects/requirements/{requirement_id}/unpublish", {
      params: { path: { requirement_id } }, body: { version, reason },
    })),
  applications: (query: ApplicationQuery, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/applications", { params: { query }, signal })),
  applicationCandidates: (query: Query, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/applications/candidates", { params: { query }, signal })),
  trials: (query: { offset: number; limit: number; status?: Schema["TrialStatus"] }, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/trials", { params: { query }, signal })),
  trial: (project_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/trial", {
        params: { path: { project_id } },
        signal,
      }),
    ),
  projectFilterOptions: (kind: ProjectFilterKind, search: string, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/filter-options/{kind}", {
      params: { path: { kind }, query: { search, offset: 0, limit: 100 } }, signal,
    })),
  recordTrialResult: (trial_id: number, body: Schema["TrialResultInput"]) =>
    result(erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/result", {
      params: { path: { trial_id } }, body,
    })),
  startTrialRetrospective: (trial_id: number, version: number) =>
    result(erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/retrospective/start", {
      params: { path: { trial_id } }, body: { version },
    })),
  correctTrialResult: (trial_id: number, body: Schema["TrialCorrection"]) =>
    result(erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/correction", { params: { path: { trial_id } }, body })),
  completeTrialRetrospective: (trial_id: number, body: Schema["TrialRetrospectiveComplete"]) =>
    result(erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/retrospective/complete", {
      params: { path: { trial_id } }, body,
    })),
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
  directInitiate: (application_id: number, version: number) =>
    result(erpApi.POST("/api/v1/annotation-projects/applications/{application_id}/direct-initiate", {
      params: { path: { application_id } }, body: { version },
    })),
  withdrawApplication: (application_id: number, version: number, reason: string) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/applications/{application_id}/withdraw", {
        params: { path: { application_id } },
        body: { version, reason },
      }),
    ),
  forceWithdrawApplication: (application_id: number, version: number, reason: string) =>
    result(
      erpApi.POST("/api/v1/annotation-projects/applications/{application_id}/force-withdraw", {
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
  updatePerson: (person_id: number, body: Schema["PersonUpdateInput"]) =>
    result(erpApi.PATCH("/api/v1/hr/people/{person_id}", { params: { path: { person_id } }, body })),
  assignmentOptions: (person_id: number, signal: AbortSignal, search = "") =>
    result(erpApi.GET("/api/v1/hr/assignment-options", { params: { query: { person_id, search, limit: 100 } }, signal })),
  departmentOptions: (signal: AbortSignal, query?: DepartmentOptionsQuery) =>
    result(erpApi.GET("/api/v1/organization/department-options", { ...(query ? { params: { query } } : {}), signal })),
  assignmentHistory: (person_id: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/hr/people/{person_id}/assignments", { params: { path: { person_id } }, signal })),
  previewAssignment: (person_id: number, body: Schema["CompanyAssignmentInput"]) =>
    result(erpApi.POST("/api/v1/hr/people/{person_id}/assignments/preview", { params: { path: { person_id } }, body })),
  changeAssignment: (person_id: number, body: Schema["CompanyAssignmentSubmitInput"]) =>
    result(erpApi.POST("/api/v1/hr/people/{person_id}/assignments", { params: { path: { person_id } }, body })),
  departments: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/organization/departments", { signal })),
  createDepartment: (body: Schema["OrganizationInput"]) =>
    result(erpApi.POST("/api/v1/organization/departments", { body })),
  updateDepartment: (organization_id: number, body: Schema["OrganizationUpdateInput"]) =>
    result(erpApi.PATCH("/api/v1/organization/departments/{organization_id}", { params: { path: { organization_id } }, body })),
  positions: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/organization/positions", { signal })),
  createPosition: (body: Schema["PositionInput"]) =>
    result(erpApi.POST("/api/v1/organization/positions", { body })),
  updatePosition: (position_id: number, body: Schema["PositionUpdateInput"]) =>
    result(erpApi.PATCH("/api/v1/organization/positions/{position_id}", { params: { path: { position_id } }, body })),
  directoryBatches: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/integrations/feishu/directory/batches", { signal })),
  directoryBatch: (batch_id: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/integrations/feishu/directory/batches/{batch_id}", { params: { path: { batch_id } }, signal })),
  requestDirectoryBatch: async () => {
    throw new Error("旧导入入口已停用，请使用带配置和版本的同步中心。");
  },
  resolveDirectoryDepartment: (batch_id: number, external_id: string, body: Schema["DepartmentResolution"]) =>
    result(erpApi.PATCH("/api/v1/integrations/feishu/directory/batches/{batch_id}/departments/{external_id}", { params: { path: { batch_id, external_id } }, body })),
  resolveDirectoryItem: (batch_id: number, open_id: string, body: Schema["ItemResolution"]) =>
    result(erpApi.PATCH("/api/v1/integrations/feishu/directory/batches/{batch_id}/items/{open_id}", { params: { path: { batch_id, open_id } }, body })),
  confirmDirectoryBatch: (batch_id: number) =>
    result(erpApi.POST("/api/v1/integrations/feishu/directory/batches/{batch_id}/confirm", { params: { path: { batch_id } } })),
  confirmDirectoryAccounts: (batch_id: number) =>
    result(erpApi.POST("/api/v1/integrations/feishu/directory/batches/{batch_id}/accounts", { params: { path: { batch_id } } })),
  customers: (query: Query, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/customers", {
        params: { query },
        signal,
      }),
    ),
  createCustomer: (body: Schema["CustomerCreate"]) =>
    result(erpApi.POST("/api/v1/annotation-projects/customers", { body })),
  updateCustomer: (customer_id: number, body: Schema["CustomerInput"]) =>
    result(
      erpApi.PATCH("/api/v1/annotation-projects/customers/{customer_id}", {
        params: { path: { customer_id } },
        body,
      }),
    ),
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
  | "linkPeople"
  | "hrPeople";
export async function options(
  kind: OptionKind,
  query: Query,
  signal: AbortSignal,
): Promise<Schema["Options"]> {
  if (kind === "linkPeople") {
    return result(erpApi.GET("/api/v1/iam/person-link-options", { params: { query }, signal }));
  }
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
