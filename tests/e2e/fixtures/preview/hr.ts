import type { PreviewRead } from "./types";

export const previewApprovalDefinitions = {
  items: ([
    ["OUTING_REQUEST", "外出申请", "PENDING"],
    ["PERSONAL_INFO_CHANGE", "主库个人信息变更申请/提交", "PAUSED"],
    ["BUSINESS_TRIP", "出差申请", "SUPPORTED"],
    ["SALARY_ADJUSTMENT", "薪资变动审批", "SUPPORTED"],
    ["POSITION_TRANSFER", "岗位变动申请", "SUPPORTED"],
    ["PROBATION_CONVERSION", "转正申请", "SUPPORTED"],
    ["REMOTE_WORK", "居家办公申请", "SUPPORTED"],
    ["RESIGNATION", "离职申请", "SUPPORTED"],
  ] as const).map(([category, name, status]) => ({
    category,
    name,
    route: `/hr-approvals/types/${category}`,
    definition_status: status === "PAUSED" ? "PENDING" : "VERIFIED",
    records_status: status,
    records_query_type: status === "SUPPORTED" ? category : null,
    can_read_records: status === "SUPPORTED",
    can_create: false,
    can_handle: false,
    reason_code: "synthetic_catalog",
    reason_text: "合成审批目录",
    verified_at: status === "PAUSED" ? null : "2026-11-18T03:45:51Z",
  })),
} satisfies PreviewRead<"/api/v1/integrations/feishu/hr-approval-definitions">;

export const previewHrResponses: Record<string, unknown> = {
  "/api/v1/integrations/feishu/hr-approval-definitions": previewApprovalDefinitions,
  "/api/v1/hr/people": { count: 1, items: [{ person_id: 7, name: "合成人员", employee_no: "SYNTH-007", person_type: "EMPLOYEE", status: "ACTIVE", employment_status: "EMPLOYED", probation_status: "UNKNOWN", conversion_date: null, organization_id: null, position_id: null, manager_id: null, position_name: null, current_company: null, current_department: null, current_position: null, assignment_version: 0, assignment_status: "NO_CURRENT_ASSIGNMENT", assignment_issue: null }] } satisfies PreviewRead<"/api/v1/hr/people">,
  "/api/v1/integrations/feishu/approvals": { count: 0, items: [], summary: {}, can_backfill: false, pending_reads: 0, read_failures: 0, statistics: { pending: 0, approved: 0, waiting: 0, needs_attention: 0, observed: 0 } } satisfies PreviewRead<"/api/v1/integrations/feishu/approvals">,
  "/api/v1/hr/personnel-changes": { count: 0, items: [] },
};
