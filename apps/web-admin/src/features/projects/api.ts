import { financialResponse } from "../../shared/finance/fieldAccess";
import type { components, paths } from "@mmos/api-client";
import { erpApi } from "../../shared/api/client";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

export type Schema = components["schemas"];
type DepartmentOptionsQuery = NonNullable<paths["/api/v1/organization/department-options"]["get"]["parameters"]["query"]>;
export type Capabilities = Schema["Capabilities"];
export type Project = Schema["ProjectOut"];
export type Query = { search: string; offset: number; limit: number };
export type PeopleQuery = Query & NonNullable<paths["/api/v1/hr/people"]["get"]["parameters"]["query"]>;
export type ProjectQuery = NonNullable<paths["/api/v1/annotation-projects/projects"]["get"]["parameters"]["query"]>;
export type ProjectFilterKind = "customer" | "pm" | "risk" | "security";
export type RequirementQuery = Query & {
  customer_id?: number;
  status?: "DRAFT" | "INCOMPLETE" | "AVAILABLE" | "CLAIMING" | "CLAIMED" | "OFFLINE";
};
export type ApplicationStage = "ACTIONABLE" | "PENDING" | "APPROVED";
export type ApplicationQuery = Query & { stage?: ApplicationStage; pm_id?: number };
export class ApiError extends Error {
  status: number;
  validationFields: { name: string; type: string; row?: number }[];
  constructor(status: number, detail: unknown) {
    super(errorText(detail, status));
    this.status = status;
    // Keep field metadata only, never the rejected input or validation context.
    this.validationFields = status === 422 && Array.isArray(detail) ? detail.flatMap(item => {
      if (!item || typeof item !== "object" || !Array.isArray(item.loc)) return [];
      const name: unknown = item.loc.at(-1);
      const index = item.loc.at(-3) === "items" ? item.loc.at(-2) : undefined;
      return typeof name === "string" ? [{ name, ...(typeof index === "number" ? { row: index } : {}), type: typeof item.type === "string" ? item.type : "" }] : [];
    }) : [];
  }
}
const validationLabels: Record<string, string> = {
  started_on: "起始日期", ended_on: "结束日期", project_name: "项目名称",
  customer_id: "客户", pm_id: "项目经理", pa_ids: "PA", qa_lead_ids: "QA",
  management_url: "管理文档链接", table_url: "产出表链接", url: "链接",
  amount: "金额", reason: "原因", employee_no: "员工编号", quoted_efficiency: "报价人效",
};
export function errorText(detail: unknown, status?: number): string {
  if (detail === "字段值不合法") return "请检查必填项及字段格式";
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail) && detail.length)
    return [...new Set(detail.map((item: unknown) => {
      if (!item || typeof item !== "object") return "请检查填写内容";
      const value = item as { msg?: unknown; loc?: unknown; type?: unknown };
      const label = Array.isArray(value.loc)
        ? value.loc.filter((part): part is string => typeof part === "string").map(part => validationLabels[part]).filter(Boolean).at(-1)
        : undefined;
      const message = value.type === "missing" ? "必填"
        : typeof value.msg === "string" && /[\u4e00-\u9fff]/.test(value.msg) ? value.msg
        : "格式或取值不符合要求";
      return label ? `${label}：${message}` : message;
    }))].join("；");
  const fallback: Record<number, string> = {
    401: "登录已失效，请重新登录",
    403: "无此操作权限，请联系管理员",
    404: "记录不存在或不可访问",
    409: "操作存在冲突，请查看最新状态后重试",
    422: "请检查必填项及字段格式",
  };
  return (status && fallback[status]) || "未能确认操作结果，请查看当前状态后重试";
}
export async function result<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
  refreshOnDenied = true,
): Promise<T> {
  let outcome: { data?: T; error?: unknown; response: Response };
  try {
    outcome = await promise;
  } catch (cause) {
    if (cause instanceof Error && cause.name === "AbortError") throw cause;
    if (
      cause instanceof TypeError
      || (cause instanceof Error && /failed to fetch|load failed|networkerror|fetch failed/i.test(cause.message))
    ) {
      throw new Error("网络连接异常，请稍后重试");
    }
    throw cause;
  }
  const { data, error, response } = outcome;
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
      window.setTimeout(() => window.dispatchEvent(new CustomEvent(PERMISSIONS_CHANGED_EVENT, { detail: { reason: "access-denied" } })), 0);
    throw failure;
  }
  return data;
}
export const api = {
  memberAttendance: (project_id: number, month: string, offset: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/member-attendance", {
      params: { path: { project_id }, query: { month, offset, limit: 20 } }, signal,
    })),
  memberProgress: (project_id: number, section: "acceptance" | "recruitment" | "output", offset: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/member-progress/{section}", {
      params: { path: { project_id, section }, query: { offset, limit: 20 } }, signal,
    }), false),
  projectMemberPermissions: (project_id: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/member-permissions", { params: { path: { project_id } }, signal })),
  saveProjectMemberPermissions: (project_id: number, body: NonNullable<paths["/api/v1/annotation-projects/projects/{project_id}/member-permissions"]["put"]["requestBody"]>["content"]["application/json"]) =>
    result(erpApi.PUT("/api/v1/annotation-projects/projects/{project_id}/member-permissions", { params: { path: { project_id } }, body })),
  projectMemberFinancialSummary: (project_id: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/member-financial-summary", { params: { path: { project_id } }, signal })),
  subprojectFieldOptions: (kind: "people" | "customers", query: Query, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/subprojects/field-options/{kind}", { params: { path: { kind }, query }, signal })),
  pmoRequirements: (query: Query, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/applications/pmo/requirements", { params: { query }, signal })),
  pmoPmOptions: (query: Query & { application_id?: number }, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/applications/pmo/pm-options", { params: { query }, signal })),
  createPmoApplication: (body: Schema["PmoApplicationCreate"]) => result(erpApi.POST("/api/v1/annotation-projects/applications/pmo", { body })),
  saveUnifiedApplication: (body: Schema["UnifiedApplicationInput"]) => result(erpApi.POST("/api/v1/annotation-projects/applications/unified", { body })),
  newApplicationPeople: (query: Query, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/applications/new/people-options", { params: { query }, signal })),
  directInitiateSubproject: (application_id: number, body: Schema["SubprojectAction"]) => result(erpApi.POST("/api/v1/annotation-projects/subprojects/applications/{application_id}/direct-initiate", { params: { path: { application_id } }, body })),
  subprojectParents: (query: Query, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/subprojects/parent-options", { params: { query }, signal })),
  subprojectInheritance: (parent_id: number, signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/subprojects/parents/{parent_id}/inheritance", { params: { path: { parent_id } }, signal })),
  saveSubproject: (body: Schema["SubprojectDraftInput"]) => result(erpApi.POST("/api/v1/annotation-projects/subprojects/applications", { body })),
  submitSubproject: (application_id: number, body: Schema["SubprojectAction"]) => result(erpApi.POST("/api/v1/annotation-projects/subprojects/applications/{application_id}/submit", { params: { path: { application_id } }, body })),
  withdrawSubproject: (application_id: number, body: Schema["SubprojectWithdraw"]) => result(erpApi.POST("/api/v1/annotation-projects/subprojects/applications/{application_id}/withdraw", { params: { path: { application_id } }, body })),
  projectPersonnel: (project_id: number, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/personnel", {
      params: { path: { project_id } }, signal,
    })),
  projectPersonnelProfile: (project_id: number, key: string, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/personnel/{key}/profile", {
      params: { path: { project_id, key } }, signal,
    })),
  projectPeople: (project_id: number, query: Query, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/people-options", {
      params: { path: { project_id }, query }, signal,
    })),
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
  projectChildren: (project_id: number, query: { offset: number; limit: number }, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/children", {
      params: { path: { project_id }, query }, signal,
    })),
  closeProject: (project_id: number, body: Schema["ProjectManualClose"]) =>
    result(erpApi.POST("/api/v1/annotation-projects/projects/{project_id}/manual-close", { params: { path: { project_id } }, body })),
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
  requirementCustomers: (query: Query & { customer_id?: number }, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/requirements/customer-options", { params: { query }, signal })),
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
  requirement: (requirement_id: number, signal: AbortSignal, refreshOnDenied = true) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/requirements/{requirement_id}", {
        params: { path: { requirement_id } },
        signal,
      }),
      refreshOnDenied,
    ),
  saveRequirement: (
    body: Schema["RequirementCreateInput"],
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
  relistRequirement: (requirement_id: number, version: number) =>
    result(erpApi.POST("/api/v1/annotation-projects/requirements/{requirement_id}/relist", {
      params: { path: { requirement_id } }, body: { version },
    })),
  unpublishRequirement: (requirement_id: number, version: number, reason: string) =>
    result(erpApi.POST("/api/v1/annotation-projects/requirements/{requirement_id}/unpublish", {
      params: { path: { requirement_id } }, body: { version, reason },
    })),
  applications: (query: ApplicationQuery, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/applications", { params: { query }, signal })),
  applicationCandidates: (query: Query, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/applications/candidates", { params: { query }, signal })),
  trials: (query: { offset: number; limit: number; status?: Schema["TrialStatus"]; search?: string; customer_id?: string; pm_id?: string; project_status?: string; started_from?: string; started_to?: string; updated_from?: string; updated_to?: string }, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/trials", { params: { query: { ...query, customer_id: query.customer_id ? Number(query.customer_id) : undefined, pm_id: query.pm_id ? Number(query.pm_id) : undefined, project_status: query.project_status as Schema["ProjectStatus"] | undefined } }, signal })),
  trial: (project_id: number, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/annotation-projects/projects/{project_id}/trial", {
        params: { path: { project_id } },
        signal,
      }),
    ),
  trialResources: (trial_id: number, kind: "recommendation" | "secondment", signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/annotation-projects/trials/{trial_id}/resources", {
      params: { path: { trial_id }, query: { kind } }, signal,
    })),
  recommendTrialPeople: (trial_id: number, body: Schema["RecommendationRequestInput"]) =>
    result(erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/resource-recommendations", {
      params: { path: { trial_id } }, body,
    })),
  requestTrialSecondment: (trial_id: number, body: Schema["SecondmentRequestInput"]) =>
    result(erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/secondment-requests", {
      params: { path: { trial_id } }, body,
    })),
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
  retryTrialReviewWork: (trial_id: number) => result(erpApi.POST("/api/v1/annotation-projects/trials/{trial_id}/retrospective/retry", { params: { path: { trial_id } } })),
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
  people: (query: PeopleQuery, signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/hr/people", { params: { query }, signal })),
  previewHistoricalPerson: (body: Schema["HistoricalPersonInput"]) =>
    result(erpApi.POST("/api/v1/hr/historical-people/preview", { body })),
  applyHistoricalPerson: (body: Schema["HistoricalPersonSubmit"]) =>
    result(erpApi.POST("/api/v1/hr/historical-people", { body })),
  checkHistoricalPerson: (employee_no: string) =>
    result(erpApi.GET("/api/v1/hr/historical-person-check", { params: { query: { employee_no } } }), false),
  historicalPersonOptions: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/hr/historical-people/options", { signal }), false),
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
    // A person-specific denial belongs in the dialog; history may still be readable.
    result(erpApi.GET("/api/v1/hr/assignment-options", { params: { query: { person_id, search, limit: 100 } }, signal }), false),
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
  createPosition: (body: Schema["PositionProfileInput"]) =>
    result(erpApi.POST("/api/v1/organization/positions", { body })),
  updatePosition: (position_id: number, body: Schema["PositionUpdateInput"]) =>
    result(erpApi.PATCH("/api/v1/organization/positions/{position_id}", { params: { path: { position_id } }, body })),
  companies: (signal: AbortSignal) =>
    result(erpApi.GET("/api/v1/organization/companies", { signal })),
  createCompany: (body: Schema["CompanyInput"]) =>
    result(erpApi.POST("/api/v1/organization/companies", { body })),
  updateCompany: (company_id: number, body: Schema["CompanyUpdateInput"]) =>
    result(erpApi.PATCH("/api/v1/organization/companies/{company_id}", { params: { path: { company_id } }, body })),
  customers: (query: Query, signal: AbortSignal) =>
    financialResponse(result(
      erpApi.GET("/api/v1/annotation-projects/customers", {
        params: { query },
        signal,
      }),
    ), "customer"),
  customer: (customer_id: number, signal: AbortSignal) =>
    financialResponse(result(erpApi.GET("/api/v1/annotation-projects/customers/{customer_id}", { params: { path: { customer_id } }, signal })), "customer"),
  deleteCustomer: (customer_id: number, version: number) =>
    result(erpApi.DELETE("/api/v1/annotation-projects/customers/{customer_id}", { params: { path: { customer_id } }, body: { version } })),
  createCustomer: (body: Schema["CustomerCreate"]) =>
    financialResponse(result(erpApi.POST("/api/v1/annotation-projects/customers", { body })), "customer"),
  updateCustomer: (customer_id: number, body: Schema["CustomerInput"]) =>
    financialResponse(result(
      erpApi.PATCH("/api/v1/annotation-projects/customers/{customer_id}", {
        params: { path: { customer_id } },
        body,
      }),
    ), "customer"),
  users: (query: Query, signal: AbortSignal) =>
    result(
      erpApi.GET("/api/v1/iam/user-options", { params: { query }, signal }),
    ),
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
