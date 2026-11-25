import type { Capabilities } from "../../../../apps/web-admin/src/features/projects/api";
import { legacyCapabilities } from "../../../../apps/web-admin/src/test/fixtures";
import type { PreviewRead } from "./types";

// Synthetic administrator menu access belongs exclusively to this preview import graph.
export const previewCapabilities: Capabilities = {
  ...legacyCapabilities, permissions_mode: "GRANULAR", person_id: 7,
  can_manage_project_signing: true, can_view_projects: true, manage_all_projects: true, manage_customers: true,
  manage_people: true, manage_organization: true, view_permission_management: true, manage_permission_management: true,
  operations: Object.fromEntries([
    "annotation.view_project", "annotation.view_project_signing", "annotation.manage_project_signing", "annotation.view_trial", "annotation.view_all_requirements", "annotation.create_requirement",
    "annotation.view_application", "annotation.view_quotation", "annotation.view_acceptance", "annotation.create_acceptance", "annotation.view_project_notifications",

    "annotation.view_settlement_invoice", "annotation.view_settlement_receipt", "annotation.view_settlement_receivable",
    "annotation.view_project_output", "annotation.view_monthly_attendance", "hr.view_people", "hr.view_assignment_history",
    "integration.view_sync", "integration.view_approval_events", "integration.configure_project_groups",
    "organization.view_departments", "organization.view_positions", "audit.view_auditevent",
  ].map(code => [code, true])),
};

export const previewOrganizationSystemResponses: Record<string, unknown> = {
  "/api/v1/annotation-projects/capabilities": previewCapabilities,
  "/api/v1/organization/departments": [{ remarks: "", sort_order: 1, organization_id: 2, organization_code: "SYNTH-D002", organization_name: "合成数据部", organization_type: "DEPARTMENT", parent_id: null, company_id: 1, company_name: "合成公司", status: "ACTIVE", version: 1 }] satisfies PreviewRead<"/api/v1/organization/departments">,
  "/api/v1/organization/positions": [{ bonus_level: "", key_position_type: "", validity_mode: "ALWAYS_ENABLED", position_id: 3, position_code: "SYNTH-POS003", position_name: "合成标注员", position_type: "POSITION", organization_id: 2, company_id: 1, company_name: "合成公司", status: "ACTIVE", version: 1 }] satisfies PreviewRead<"/api/v1/organization/positions">,
  "/api/v1/integrations/feishu/configs": [],
  "/api/v1/integrations/feishu/directory/batches": [],
  "/api/v1/integrations/project-groups/configurations": [],
  "/api/v1/integrations/project-groups/projects/12": { state: null, chat_id: "", excluded_member_count: 0, group_name: "", member_count: 0, reason: "", request_id: null, verified_member_count: 0 },
  "/api/v1/audit/security-events": { total: 1, items: [{ id: 1, actor_id: 1, actor_name: "合成预览管理员", target_user_id: null, target_user_name: "—", action: "login_succeeded", outcome: "SUCCESS", request_id: "SYNTH-TRACE", created_at: "2026-10-20T00:00:00Z" }] },
  "/api/v1/iam/authorization/state": { revision: 1, notice: "合成预览权限配置", catalog: [], roles: [], bindings: [], exceptions: [], people: [], departments: [], positions: [], legacy: [], events: [] },
  "/api/v1/iam/authorization/legacy": { count: 0, items: [] },
  "/api/v1/iam/authorization/events": { count: 0, items: [] },
  "/api/v1/iam/authorization/archives": { count: 0, items: [] },
};
