import type { Schema } from "../features/projects/api";

export const quotationFixture: Schema["QuotationOut"] = {
  flow_revision: 1,
  project_type: "ORDINARY", source_type: "ORDINARY", source_application_id: null,
  quote_id: 21, version: 7, project_id: 12, project_code: "TEST-012", project_name: "报价快照",
  customer_name: "合成客户", pm_name: "项目 PM", project_status: "QUOTING", pricing_method: "计件",
  unit_price: "2.123456", submitted_round_count: 1, stage: "SUBMITTED", status: "SUBMITTED",
  round: 1, previous_quote_id: null, currency: "CNY", project_plan: "提交计划",
  theoretical_output: "预期产值描述", profit_file_id: null, profit_url: "https://example.com/profit",
  created_by_id: 2, submitted_by_id: 2, submitted_at: "2026-10-14T01:00:00Z",
  created_at: "2026-10-14T00:00:00Z", updated_at: "2026-10-14T01:00:00Z",
  requires_signing_confirmation: false, signing_required_at_review: null,
  aidp_project_id: "", aidp_subproject_id: "", signing_confirmation_result: "", signing_confirmed_at: null,
  signing_file_id: null, signing_file_name: "", signing_file_content_type: "",
  quoted_efficiency: null, quoted_efficiency_visible: false,
  capabilities: { can_confirm_signing: false, can_submit_directly: false, can_adjust_history: false, can_apply_amendment: false, can_request_amendment: false, can_create: false, can_edit: false, can_submit: false, can_review: true, can_requote: false },
  source: { project_type: "ORDINARY", project_id: 12, project_code: "TEST-012", project_name: "报价快照", customer_id: 2,
    customer_name: "合成客户", requirement_id: 3, requirement_code: "REQ-3", requirement_name: "需求",
    requirement_pricing_method: "计件", initiation_id: 4, initiation_status: "APPROVED", pm_id: 8,
    pm_name: "项目 PM", trial_id: 5, trial_result: "SUCCESS", trial_status: "SUCCEEDED",
    trial_result_revision_id: 6, trial_result_revision: 1 },
  events: [], history: [],
};
