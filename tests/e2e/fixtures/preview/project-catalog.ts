import { projectFixture } from '../../../../apps/web-admin/src/test/fixtures';

export const signing = { project_id: 12, required: true, version: 1, state: "PENDING", can_manage: true, can_view_quotation: true, aidp_project_id: "", aidp_subproject_id: "", signing_confirmed_at: null, signing_file_id: null, signing_file_name: "", signing_file_content_type: "", remarks: "", updated_by_name: "", updated_at: null, history: [] };
export const previewProjects = [
  { ...projectFixture, project_id: 12, signing_summary: { ...signing, quote_id: null, quote_round: null, latest_quote_status: null, has_newer_quote: false, signing_confirmation_result: "" }, project_code: "MC2026100012", project_name: "多语种客服语音质量评估", customer_name: "远川智能", pm_name: "林清", business_type: "语音标注", confidentiality_level: "L2", started_on: "2026-10-01", ended_on: "2026-11-30", status: "QUOTING" },
  { ...projectFixture, project_id: 13, project_code: "MC2026100013", project_name: "驾驶场景目标识别与数据复核", customer_name: "星行科技", pm_name: "周然", business_type: "图像标注", confidentiality_level: "L3", started_on: "2026-10-10", ended_on: "2026-12-31", status: "OPERATING" },
  { ...projectFixture, project_id: 14, project_code: "MC2026100014", project_name: "知识库问答对精细化标注", customer_name: "远川智能", pm_name: "林清", business_type: "文本标注", confidentiality_level: "L1", started_on: "2026-10-12", ended_on: "2026-12-20", status: "TRIAL", risk_level: "中" },
  { ...projectFixture, project_id: 15, project_code: "MC2026100015", project_name: "智能座舱多轮对话数据建设", customer_name: "行知汽车", pm_name: "沈晓", business_type: "语音标注", confidentiality_level: "L2", started_on: "2026-09-15", ended_on: "2026-11-15", status: "ACCEPTING" },
  { ...projectFixture, project_id: 16, project_code: "MC2026100016", project_name: "工业设备巡检图像分割", customer_name: "智造科技", pm_name: "周然", business_type: "图像标注", confidentiality_level: "L1", started_on: "2026-10-15", ended_on: "2027-01-20", status: "ESTABLISHED" },
];
