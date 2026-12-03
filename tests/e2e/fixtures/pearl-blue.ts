import { test, type Page } from "@playwright/test";
import { fullFinanceAccess } from "../../../apps/web-admin/src/test/financeFixtures";
import { legacyCapabilities, projectFixture } from "../../../apps/web-admin/src/test/fixtures";
import { previewApprovalDefinitions } from "./preview/hr";

export const syntheticName = "合成测试 · 多语种数据质量与跨团队协作长名称";
const collection = <T>(item: T) => ({ count: 1, items: [item] });

/** Real screens, synthetic HTTP only. Missing fixtures and writes fail closed. */
export async function pearlBlueApi(page: Page) {
  const unexpected: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const responses: Record<string, unknown> = {
    "/api/v1/iam/session": { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "合成测试管理员", employee_no: "SYNTH-001", permissions: ["audit.view_auditevent"] } },
    "/api/v1/annotation-projects/capabilities": { ...legacyCapabilities, permissions_mode: "GRANULAR", can_view_projects: true, manage_customers: true, view_permission_management: true, manage_permission_management: true, finance_fields: { customer: fullFinanceAccess("customer") }, operations: { "annotation.view_project": true, "annotation.view_customers": true, "annotation.create_customer": true, "hr.view_people": true, "integration.view_approval_events": true, "integration.view_sync": true, "annotation.view_project_output": true, "annotation.view_monthly_attendance": true, "audit.view_auditevent": true } },
    "/api/v1/approvals/todos/count": { count: 0 },
    "/api/v1/annotation-projects/notifications/unread-count": { unread_count: 0 },
    "/api/v1/annotation-projects/projects/12/children": { count: 0, items: [] },
    "/api/v1/annotation-projects/projects/12": { ...projectFixture, project_id: 12, project_name: syntheticName, status: "QUOTING" },
    "/api/v1/integrations/project-groups/projects/12": { state: null, chat_id: "", excluded_member_count: 0, group_name: "", member_count: 0, reason: "", request_id: null, verified_member_count: 0 },
    "/api/v1/hr/people": collection({ person_id: 7, name: syntheticName, employee_no: "SYNTH-007", person_type: "EMPLOYEE", status: "ACTIVE", employment_status: "EMPLOYED", probation_status: "UNKNOWN", conversion_date: null, organization_id: null, position_id: null, manager_id: null, position_name: null, current_company: null, current_department: null, current_position: null, assignment_version: 0, assignment_status: "NO_CURRENT_ASSIGNMENT", assignment_issue: null }),
    "/api/v1/annotation-projects/customers": collection({ customer_id: 1, customer_code: "SYNTH-C001", customer_name: syntheticName, project_prefix: "SYNTH", requires_quotation_signing: true, status: "ACTIVE", field_access: fullFinanceAccess("customer") }),
    "/api/v1/integrations/feishu/configs": [],
    "/api/v1/integrations/feishu/directory/batches": [],
    "/api/v1/integrations/feishu/hr-approval-definitions": previewApprovalDefinitions,
    "/api/v1/integrations/feishu/approvals": { ...collection({ instance_code: "SYNTH-APPROVAL", latest_event_id: 1, serial_number: null, approval_type: "POSITION_TRANSFER", person_id: 7, employee_no: "SYNTH-007", person_name: syntheticName, feishu_status: "PENDING", erp_status: "OBSERVED", metadata_status: "NOT_READ", metadata_error_code: "", occurred_at: null, received_at: "2026-10-20T00:00:00Z", effective_at: null, personnel_change_ids: [], read_only: true, can_retry_execution: false }), summary: { OBSERVED: 1 }, statistics: { pending: 1, approved: 0, waiting: 0, needs_attention: 0, observed: 1 } },
    "/api/v1/audit/security-events": { total: 1, items: [{ id: 1, actor_id: 1, actor_name: syntheticName, target_user_id: null, target_user_name: "—", action: "login_succeeded", outcome: "SUCCESS", request_id: "SYNTH-TRACE", created_at: "2026-10-20T00:00:00Z" }] },
    "/api/v1/iam/authorization/state": { revision: 1, notice: "合成测试权限配置", catalog: [{ code: "annotation.view_project", name: "查看本人项目", module: "annotation", supported_scopes: ["self", "all"], integration_status: "integrated" }], roles: [], bindings: [], exceptions: [], people: [], departments: [], positions: [], legacy: [], events: [] },
    "/api/v1/annotation-projects/output-workspace": { today: "2026-10-20", date_from: "2026-10-01", date_to: "2026-10-20", recent_date_from: "2026-10-01", ...collection({ project_id: 12, project_code: "SYNTH-P012", project_name: syntheticName, customer_name: "合成客户", pm_name: "合成项目经理", source_status: "UNCONFIGURED", sync_status: "NOT_STARTED", source_version: 0, logical_source_id: "", can_view_source: false, can_edit_source: false, can_sync: false, can_sync_permission: false, can_view_output: false, can_bypass_backfill: false, sync_ready: false, summary: null, latest_job: null, incomplete_metrics: null, person_entry_count: null, pending_quantity: null, last_successful_collection_at: null }) },
    "/api/v1/annotation-projects/attendance/test-clock": { enabled: false, mode: "DISABLED", active: false, can_manage: false, revision: 0, timezone: "Asia/Shanghai", real_now: "2026-10-20T00:00:00Z", business_now: "2026-10-20T00:00:00Z", expires_at: null },
  };
  // The first navigation starts from about:blank, so compare it against the configured baseURL.
  // It follows E2E_BASE_URL or the random frontend port chosen by run-smoke-e2e.py.
  const baseURL = test.info().project.use.baseURL;
  if (!baseURL) throw new Error("pearlBlueApi requires a configured baseURL");
  const baseOrigin = new URL(baseURL).origin;
  await page.route("**/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== (page.url() === "about:blank" ? baseOrigin : new URL(page.url()).origin)) {
      unexpected.push(`External ${request.method()} ${url.origin}`);
      return route.abort();
    }
    if (!url.pathname.startsWith("/api/")) return route.continue();
    if (request.method() !== "GET" || !(url.pathname in responses)) {
      unexpected.push(`${request.method()} ${url.pathname}`);
      return route.fulfill({ status: 599, json: { detail: "Unconfigured synthetic API or forbidden write" } });
    }
    return route.fulfill({ json: responses[url.pathname] });
  });
  return { unexpected, errors };
}
