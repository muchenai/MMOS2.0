import { Descriptions, Typography } from "antd";
import "./application-detail.css";

const fields = { main_project_name: "主项目", customer_name: "客户", task_type: "任务类型", security_level: "密级", risk_level: "风险等级", start_date: "起始日期", terminal: "终端", customer_manager: "客户经理", project_tag: "项目标记", purpose: "创建用途", execution_plan: "执行计划", key_progress: "关键进展", remarks: "备注", management_document_url: "管理文档", pm_name: "主项目 PM", pa: "PA", qa_lead: "QA 负责人", deputy_pm: "代理 PM", mentor_pm: "带教 PM" };
export function SubprojectInheritance({ snapshot }: { snapshot: Record<string, unknown> }) {
  return <section className="subproject-inheritance" aria-label="继承自主项目">
    <Typography.Title level={4}>继承自主项目</Typography.Title>
    <Typography.Paragraph type="secondary">以下业务资料和角色随本次申请保存；子项目 PM 为发起人。</Typography.Paragraph>
    <Descriptions size="small" bordered column={{ xs: 1, sm: 2, lg: 3 }} items={Object.entries(fields).map(([key, label]) => ({ key, label, children: String(snapshot[key] || "—") }))} />
  </section>;
}
