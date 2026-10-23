import type { Capabilities, Project, Schema } from "../features/projects/api";

export const legacyCapabilities: Capabilities = {
  can_view_own_project_notifications: false, flow_revision: 1, can_view_settlement: false, can_manage_settlement: false, can_record_receipt: false,
  permissions_mode: "LEGACY", operations: {}, person_id: null,
  can_pmo_ordinary_initiate: false, can_direct_create_project: false, can_edit_projects: false, can_view_projects: false,
  manage_all_projects: false, manage_customers: false, manage_people: false, manage_person_links: false,
  manage_organization: false, manage_assignments: false, manage_directory_sync: false,
  view_permission_management: false, manage_permission_management: false,
};
export const projectFixture: Project = {
  flow_revision: 1,
  project_group_state: null, project_group_chat_id: "",
  project_type: "ORDINARY", non_applicable_stages: [],
  signing_summary: null,
  terminal: "", customer_manager: "", project_tag: "", pa_name: "", qa_lead_name: "", deputy_pm_name: "", mentor_pm_name: "",
  can_create_acceptance: false, can_request_execution_recruitment: false, can_retry_execution_recruitment: false,
  execution_plan: "",
  commercial_workflow_version: 1, can_view_finance: false,
  lifecycle_actions: [], can_view_acceptance: false, can_view_settlement_summary: false,
  can_view_settlement_invoice: false, can_view_settlement_receipt: false, can_view_settlement_receivable: false,
  acceptance_summary: "尚无验收批次", invoice_status: "HIDDEN", receipt_status: "HIDDEN",
  project_id: 1, project_code: "P1", project_name: "项目", requirement_id: 1, requirement_name: "需求",
  customer_id: 1, customer_name: "客户", pm_id: 1, pm_name: "PM", parent: null,
  purpose: "试标", remarks: "", key_progress: "", management_document_url: "",
  business_type: "标注", confidentiality_level: "内部", risk_level: null, started_on: null, ended_on: null,
  status: "TRIAL", version: 1, created_at: "2026-09-30T00:00:00Z", updated_at: "2026-09-30T00:00:00Z",
  can_edit: false, can_edit_basics: false, can_update_progress: false, can_reassign: false, can_void: false,
  can_view_history: false, can_view_trial: false,
};
export const applicationFixture: Schema["InitiationApplicationOut"] = {
  flow_revision: 1,
  assignment_version: 0, can_reassign: false, can_view_quotation: true, routing_mode: "LEGACY",
  parent_name: null,
  requires_business_fields: false,
  requires_quotation_confirmation: false,
  initiation_entry: "PM", initiator_id: null, initiator_name: "", can_assign_pm: false,
  project_type: "ORDINARY", parent_id: null, parent_version: null, entry_source: null, entry_parent_id: null, inheritance_snapshot: {}, quotation: null,
  id: 1, requirement_id: 1, responsible_pm_id: 1, status: "EDITING", version: 1,
  snapshot: { project_name: "申请", customer_id: 1, task_type: "标注", start_date: "2026-10-01" },
  project_id: null, project_code: null, project_status: null, review: null,
  can_edit: false, can_submit: false, can_withdraw: false, can_review: false,
  can_approve: false, can_return: false, can_force_withdraw: false,
  can_direct_initiate: false, can_convert_to_direct: false, todo_id: null,
  initiation_method: null, initiation: null, review_history: [],
  created_at: "2026-09-30T00:00:00Z", updated_at: "2026-09-30T00:00:00Z",
};
export const trialFixture: Schema["TrialOut"] = {
  flow_revision: 1, responsibility: "", can_retry_work: false, work_update_status: "COMPLETE",
  trial_id: 1, project_id: 1, status: "IN_PROGRESS", project_status: "TRIAL", result: "", version: 1,
  can_record_result: false, can_start_retrospective: false, can_complete_retrospective: false,
  can_record_failure: false, can_correct_failure: false,
  can_correct_result: false, can_request_recommendation: false, can_request_secondment: false, can_request_recruitment: false,
  started_at: null, first_result_at: null, retrospective_completed_at: null, revisions: [],
  failure_reason: "", retrospective_content: "", lessons_learned: "", improvement_actions: "", material_url: "",
};
export const requirementFixture: Schema["RequirementOut"] = {
  flow_revision: 1, can_relist: false,
  can_unpublish: false, expires_at: null, unpublished_at: null, unpublish_reason: "", unpublish_source: "",
  id: 1, requirement_code: "REQ1", name: "需求", customer_id: 1, business_type: "标注", status: "DRAFT", version: 1,
  source_text: "", confidentiality_level: "", business_tags: "", domain_knowledge: "", expected_city: "", languages: "",
  daily_hours: "", personnel_level: "", personnel_profile: "", pricing_method: "", rule_document_url: "", target_accuracy: "", target_efficiency: "", tool_capabilities: "",
  can_edit: false, can_submit: false, can_claim: false,
};
