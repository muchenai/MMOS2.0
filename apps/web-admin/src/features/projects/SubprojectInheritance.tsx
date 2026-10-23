import { Descriptions, Typography } from "antd";
import { roleDisplay } from "./applicationFieldDefinitions";
import "./application-detail.css";

const fields = { main_project_name: "主项目", customer_name: "客户", task_type: "任务类型", security_level: "密级", risk_level: "风险等级", start_date: "起始日期", terminal: "终端", customer_manager: "客户经理", project_tag: "项目标记", purpose: "创建用途", execution_plan: "执行计划", key_progress: "关键进展", remarks: "备注", management_document_url: "管理文档", pm_name: "主项目 PM", pa: "PA", qa_lead: "QA 负责人", deputy_pm: "代理 PM", mentor_pm: "带教 PM" };
export function SubprojectInheritance({ snapshot, pmo = false, compact = false }: { snapshot: Record<string, unknown>; pmo?: boolean; compact?: boolean }) {
  return <section className="subproject-inheritance" aria-label="继承自主项目">
    <Typography.Title level={4}>业务资料与人员分工</Typography.Title>
    <Typography.Paragraph type="secondary">{pmo ? "子项目 PM 由 PMO 指定，发起人保留为实际发起的 PMO。" : "项目经理按立项权限确定。"}审核以提交时冻结的子项目最终资料为准，不跟随主项目后续变化。</Typography.Paragraph>
    <Descriptions size="small" bordered column={{ xs: 1, sm: 2, lg: compact ? 2 : 3 }} styles={compact ? { label: { width: 110 } } : undefined} items={Object.entries(fields).map(([key, label]) => ({ key, label, children: key === "pa" || key === "qa_lead" ? roleDisplay(snapshot, key) : String(snapshot[key] || "—") }))} />
  </section>;
}
