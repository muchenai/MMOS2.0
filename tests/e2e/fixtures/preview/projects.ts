import { applicationFixture, requirementFixture, trialFixture } from "../../../../apps/web-admin/src/test/fixtures";
import { quotationFixture } from "../../../../apps/web-admin/src/test/quotationFixture";
import { nexerpRolloutResponses } from "../nexerp-rollout";
import type { PreviewRead } from "./types";

const requirement = { ...requirementFixture, id: 31, requirement_code: "SYNTH-REQ-031", name: "合成视觉需求", customer_name: "合成客户", can_edit: true };
const application = { ...applicationFixture, id: 9, snapshot: { ...applicationFixture.snapshot, project_name: "合成立项申请" } };
const trial = { ...trialFixture, trial_id: 14, project_id: 12 };
const quote = { ...quotationFixture, project_name: "合成报价项目" };

// Exact paths only. Queries intentionally return the same immutable sample.
export const previewProjectResponses: Record<string, unknown> = {
  "/api/v1/annotation-projects/trials": { count: 1, items: [{ ...trial, project_code: "SYNTH-P012", project_name: "合成试标项目", updated_at: "2026-10-20T00:00:00Z" }] } satisfies PreviewRead<"/api/v1/annotation-projects/trials">,
  "/api/v1/annotation-projects/trials/summary": nexerpRolloutResponses["/api/v1/annotation-projects/trials/summary"],
  "/api/v1/annotation-projects/projects/12/trial": trial,
  "/api/v1/annotation-projects/requirements": { count: 1, items: [requirement] },
  "/api/v1/annotation-projects/requirements/31": requirement,
  "/api/v1/annotation-projects/applications": { count: 1, items: [application] },
  "/api/v1/annotation-projects/applications/candidates": { can_claim: true, count: 1, items: [{ application_id: 9, customer_name: "合成客户", kind: "APPLICATION", parent_id: null, pm_name: "合成项目经理", project_code: null, project_name: "合成立项申请", project_type: "ORDINARY", requirement_code: "SYNTH-REQ-031", requirement_id: 31, row_key: "application-9", status: "EDITING", task_type: "标注", updated_at: "2026-10-20T00:00:00Z" }] },
  "/api/v1/annotation-projects/applications/summary": { pending: 0, my_drafts: 1, my_returned: 0 },
  "/api/v1/annotation-projects/applications/9": application,
  "/api/v1/annotation-projects/options/customers": nexerpRolloutResponses["/api/v1/annotation-projects/options/customers"],
  "/api/v1/approvals/todos/8": nexerpRolloutResponses["/api/v1/approvals/todos/8"],
  "/api/v1/annotation-projects/quotations": { count: 1, items: [quote], summary: { WAITING_QUOTE: 0, DRAFT: 0, RETURNED: 0, SUBMITTED: 1, SUCCEEDED: 0 } },
  "/api/v1/annotation-projects/projects/12/quotation-context": { flow_revision: 1,
    source: quote.source, latest_quote: quote, capabilities: quote.capabilities, blocked_reason: "", history: [], commercial_workflow_version: 1, eligible: true, pricing_methods: ["计件"], project_id: 12, requires_signing_confirmation: false,
  } satisfies PreviewRead<"/api/v1/annotation-projects/projects/{project_id}/quotation-context">,
  "/api/v1/annotation-projects/quotations/21": quote,
  "/api/v1/annotation-projects/projects/12/quotation-amendments": { count: 0, items: [] },
  "/api/v1/annotation-projects/output-workspace": {
    today: "2026-10-20", date_from: "2026-10-01", date_to: "2026-10-20", recent_date_from: "2026-10-01", count: 1,
    items: [{ project_id: 12, project_code: "SYNTH-P012", project_name: "合成产出项目", customer_name: "合成客户", pm_name: "合成项目经理", source_status: "UNCONFIGURED", sync_status: "NOT_STARTED", source_version: 0, logical_source_id: "", can_view_source: false, can_edit_source: false, can_sync: false, can_sync_permission: false, can_view_output: false, can_bypass_backfill: false, sync_ready: false, summary: null, latest_job: null, incomplete_metrics: null, person_entry_count: null, pending_quantity: null, last_successful_collection_at: null }],
  } satisfies PreviewRead<"/api/v1/annotation-projects/output-workspace">,
  "/api/v1/annotation-projects/attendance/test-clock": { enabled: false, mode: "DISABLED", active: false, can_manage: false, revision: 0, timezone: "Asia/Shanghai", real_now: "2026-10-20T00:00:00Z", business_now: "2026-10-20T00:00:00Z", expires_at: null } satisfies PreviewRead<"/api/v1/annotation-projects/attendance/test-clock">,
  "/api/v1/annotation-projects/attendance/months/capabilities": { can_read: true, can_submit: false, can_manage_scope: false, can_view_summary: false, can_reconcile_duplicates: false, default_owner_pm_id: 7, selectable_months: ["2026-10", "2026-09"], template_headers: [] } satisfies PreviewRead<"/api/v1/annotation-projects/attendance/months/capabilities">,
  "/api/v1/annotation-projects/attendance/months/owners": { total: 1, items: [{ id: 7, name: "合成项目经理", code: "SYNTH-PM7", employee_no: "SYNTH-PM7" }] } satisfies PreviewRead<"/api/v1/annotation-projects/attendance/months/owners">,
  "/api/v1/annotation-projects/attendance/months": { total: 0, items: [] } satisfies PreviewRead<"/api/v1/annotation-projects/attendance/months">,
};
