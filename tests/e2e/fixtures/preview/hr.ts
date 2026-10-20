import type { PreviewRead } from "./types";

export const previewHrResponses: Record<string, unknown> = {
  "/api/v1/hr/people": { count: 1, items: [{ person_id: 7, name: "合成人员", employee_no: "SYNTH-007", person_type: "EMPLOYEE", status: "ACTIVE", employment_status: "EMPLOYED", probation_status: "UNKNOWN", conversion_date: null, organization_id: null, position_id: null, manager_id: null, position_name: null, current_company: null, current_department: null, current_position: null, assignment_version: 0, assignment_status: "NO_CURRENT_ASSIGNMENT", assignment_issue: null }] } satisfies PreviewRead<"/api/v1/hr/people">,
  "/api/v1/integrations/feishu/approvals": { count: 0, items: [], summary: {}, statistics: { pending: 0, approved: 0, waiting: 0, needs_attention: 0, observed: 0 } } satisfies PreviewRead<"/api/v1/integrations/feishu/approvals">,
  "/api/v1/hr/personnel-changes": { count: 0, items: [] },
};
