import { applicationFixture, legacyCapabilities, projectFixture, trialFixture } from "../../../apps/web-admin/src/test/fixtures";
import { previewFinanceResponses } from "./preview/finance";

/** Additional exact-path synthetic reads; reusable by the separate preview task. */
export const nexerpRolloutResponses: Record<string, unknown> = {
  "/api/v1/annotation-projects/capabilities": {
    ...legacyCapabilities, permissions_mode: "GRANULAR", can_view_projects: true,
    manage_customers: true, view_permission_management: true, manage_permission_management: true,
    operations: Object.fromEntries([
      "annotation.view_project", "annotation.view_trial", "annotation.view_all_requirements", "annotation.create_requirement",
      "annotation.view_application", "annotation.view_settlement_invoice", "annotation.view_settlement_receipt",
      "annotation.view_settlement_receivable", "hr.view_people", "integration.view_sync", "integration.view_approval_events",
      "annotation.view_project_output", "annotation.view_monthly_attendance", "audit.view_auditevent",
    ].map(code => [code, true])),
  },
  "/api/v1/annotation-projects/trials": { count: 1, items: [{ ...trialFixture, trial_id: 14, project_id: 12, project_code: "SYNTH-P012", project_name: "合成试标项目", status: "IN_PROGRESS" }] },
  "/api/v1/annotation-projects/trials/summary": { in_progress: 1, retrospective: 0, succeeded: 0, failed: 0 },
  "/api/v1/annotation-projects/options/customers": { count: 1, items: [{ id: 1, label: "SYNTH-C001 · 合成客户" }] },
  "/api/v1/annotation-projects/projects": { count: 1, items: [{ ...projectFixture, project_id: 12, project_name: "合成财务项目" }] },
  "/api/v1/annotation-projects/finance/invoice-matters": previewFinanceResponses["/api/v1/annotation-projects/finance/invoice-matters"],
  "/api/v1/annotation-projects/settlement/invoices": previewFinanceResponses["/api/v1/annotation-projects/settlement/invoices"],
  "/api/v1/annotation-projects/settlement/invoices/summary": { pending_amount: "0.00", month_issued_amount: "12345.67", month_reversed_amount: "0.00", partial: false, as_of: "2026-10-20" },
  "/api/v1/approvals/todos/8": {
    id: 8, type: "PROJECT_INITIATION", title: "合成立项审核", application_id: 9,
    customer_name: "合成客户", initiator_id: 2, initiator_name: "合成申请人", initiator_department_name: "合成部门",
    round: 1, status: "PENDING", created_at: "2026-10-20T02:30:00Z", handled_at: null, can_review: true,
    submitted_snapshot: { project_name: "合成试标项目", customer_name: "合成客户", task_type: "语音标注", start_date: "2026-10-21", purpose: "原业务字段与处理校验保留。" },
    application: { ...applicationFixture, id: 9, can_approve: true, can_return: true },
  },
};
