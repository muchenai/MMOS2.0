import { projectFixture, applicationFixture } from "../../../apps/web-admin/src/test/fixtures";
import { quotationFixture } from "../../../apps/web-admin/src/test/quotationFixture";
import { previewProjectResponses } from "./preview/projects";
import { previewFinanceResponses } from "./preview/finance";
import { previewHrResponses } from "./preview/hr";
import { previewOrganizationSystemResponses } from "./preview/organization-system";
import { previewTodoResponses } from "./preview/todos";

// Synthetic HTTP data shared by browser acceptance and the isolated visual preview.
// Keep browser tooling and production behavior out of this module.
const signing = { project_id: 12, required: true, version: 1, state: "PENDING", can_manage: true, can_view_quotation: true, aidp_project_id: "", aidp_subproject_id: "", signing_confirmed_at: null, signing_file_id: null, signing_file_name: "", signing_file_content_type: "", remarks: "", updated_by_name: "", updated_at: null, history: [] };
const projects = [
  { ...projectFixture, project_id: 12, signing_summary: { ...signing, quote_id: null, quote_round: null, latest_quote_status: null, has_newer_quote: false, signing_confirmation_result: "" }, project_code: "MC2026100012", project_name: "多语种客服语音质量评估", customer_name: "远川智能", pm_name: "林清", business_type: "语音标注", confidentiality_level: "L2", started_on: "2026-10-01", ended_on: "2026-11-30", status: "QUOTING" },
  { ...projectFixture, project_id: 13, project_code: "MC2026100013", project_name: "驾驶场景目标识别与数据复核", customer_name: "星行科技", pm_name: "周然", business_type: "图像标注", confidentiality_level: "L3", started_on: "2026-10-10", ended_on: "2026-12-31", status: "OPERATING" },
  { ...projectFixture, project_id: 14, project_code: "MC2026100014", project_name: "知识库问答对精细化标注", customer_name: "远川智能", pm_name: "林清", business_type: "文本标注", confidentiality_level: "L1", started_on: "2026-10-12", ended_on: "2026-12-20", status: "TRIAL", risk_level: "中" },
  { ...projectFixture, project_id: 15, project_code: "MC2026100015", project_name: "智能座舱多轮对话数据建设", customer_name: "行知汽车", pm_name: "沈晓", business_type: "语音标注", confidentiality_level: "L2", started_on: "2026-09-15", ended_on: "2026-11-15", status: "ACCEPTING" },
  { ...projectFixture, project_id: 16, project_code: "MC2026100016", project_name: "工业设备巡检图像分割", customer_name: "智造科技", pm_name: "周然", business_type: "图像标注", confidentiality_level: "L1", started_on: "2026-10-15", ended_on: "2027-01-20", status: "ESTABLISHED" },
];
const quotationTask = {
  id: 5, type: "PROJECT_QUOTATION", title: "多语种客服语音质量评估与精细化标注项目", project_id: 12, quote_id: 21,
  customer_name: "远川智能科技有限公司", initiator_name: "林清", initiator_department_name: "数据交付一部", status: "PENDING", round: 2,
  initiator_id: 2, created_at: "2026-10-14T02:30:00Z", handled_at: null, can_review: true,
  submitted_snapshot: { project_name: "多语种客服语音质量评估与精细化标注项目", customer_name: "远川智能科技有限公司", task_type: "语音标注", security_level: "L2",
    pricing_method: "计件", unit_price: "2.123456", pm_name: "林清",
    project_plan: "先完成 500 条样本的规则对齐，再分批交付正式数据。\n每批数据由独立质检人员复核，争议样本保留原始标注与复核意见，便于客户追溯。",
    theoretical_output: "计划在四周内完成 60,000 条有效语音标注，按客户验收通过的有效条数结算。", profit_url: "https://example.com/review/estimate" },
  quotation: { ...quotationFixture, project_code: "MC2026100012", project_name: "多语种客服语音质量评估", customer_name: "远川智能科技有限公司", pm_name: "林清" },
};
const initiationTask = {
  ...quotationTask, id: 7, type: "PROJECT_INITIATION", title: "智能座舱多轮对话数据建设与质量复核", quote_id: undefined,
  routing_mode: "LEGACY", assignment_version: 0, can_reassign: false, application_id: 9,
  quotation: undefined, round: 1, initiator_name: "沈晓", initiator_department_name: "交付二部", customer_name: "行知汽车",
  submitted_snapshot: { project_type: "ORDINARY", project_name: "智能座舱多轮对话数据建设与质量复核", customer_name: "行知汽车", task_type: "语音标注", start_date: "2026-11-01", pm_name: "沈晓", pa: "林清、陈宁", qa_lead: "周然", purpose: "完成座舱多轮对话样本建设，重点复核上下文一致性与任务完成率。", risk_level: "中" },
  application: { ...applicationFixture, id: 9, status: "SUBMITTED", can_approve: true, can_return: true, review_history: [], routing_mode: "LEGACY", assignment_version: 0, can_reassign: false },
};

export const nexerpPreviewResponses: Record<string, unknown> = {
  "/api/v1/iam/session": { authenticated: true, configured: true, user: { id: 1, display_name: "陈宁", employee_no: "SAMPLE001", permissions: [] } },
  "/api/v1/approvals/todos/count": { count: 3 },
  "/api/v1/approvals/todos": { count: 3, items: [quotationTask, initiationTask, { ...quotationTask, id: 6, title: "驾驶场景目标识别与复杂道路多模态数据复核项目（需签单确认）", customer_name: "星行科技", initiator_name: "周然", round: 1 }] },
  "/api/v1/approvals/todos/5": quotationTask,
  "/api/v1/approvals/todos/6": { ...quotationTask, id: 6, quotation: { ...quotationTask.quotation, requires_signing_confirmation: true } },
  "/api/v1/approvals/todos/7": initiationTask,
  "/api/v1/annotation-projects/project-notifications": { count: 2, unread_count: 1, items: [
    { id: 1, project_id: 12, project_name: "多语种客服语音质量评估", event: "PAUSE", reason: "等待客户确认修订后的标注规则，暂停新增任务。已完成批次继续复核。", actor_name: "林清", created_at: "2026-10-29T01:30:00Z", is_read: false },
    { id: 2, project_id: 13, project_name: "驾驶场景目标识别与数据复核", event: "RESUME", reason: "客户已确认样本口径，恢复正常交付。", actor_name: "周然", created_at: "2026-10-28T08:30:00Z", is_read: true },
  ] },
  "/api/v1/annotation-projects/output-notices": { count: 1, unread_count: 1, items: [{ id: 1, read_at: null, created_at: "2026-10-29T03:00:00Z", can_view_task: true, summary: { project_name: "智能座舱多轮对话数据建设与质量复核", status: "PARTIAL", date_from: "2026-10-20", date_to: "2026-10-28", job_id: 3 } }] },
  "/api/v1/annotation-projects/projects/12/signing": signing,

  "/api/v1/annotation-projects/projects": { count: projects.length, items: projects },
  "/api/v1/annotation-projects/projects/12": projects[0],
  "/api/v1/annotation-projects/projects/filter-options/customer": { items: [{ value: "1", label: "远川智能" }, { value: "2", label: "星行科技" }] },
  "/api/v1/annotation-projects/projects/filter-options/pm": { items: [{ value: "7", label: "林清" }, { value: "8", label: "周然" }] },
  "/api/v1/annotation-projects/projects/filter-options/risk": { items: [{ value: "中", label: "中" }] },
  "/api/v1/annotation-projects/projects/filter-options/security": { items: [{ value: "L1", label: "L1" }, { value: "L2", label: "L2" }, { value: "L3", label: "L3" }] },
  ...previewProjectResponses,
  ...previewFinanceResponses,
  ...previewHrResponses,
  ...previewOrganizationSystemResponses,
  ...previewTodoResponses,
};
