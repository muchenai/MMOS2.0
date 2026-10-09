import { useState, type ReactNode } from "react";
import { Button, Tabs, Tooltip } from "antd";
import { InfoCircleOutlined } from "@ant-design/icons";
import type { Project } from "../api";
import { safeLink } from "../fieldDefinitions";
import { EnumTag } from "../../../shared/presentation/EnumTag";
import { formatDateTime } from "../../../shared/presentation/dateTime";

type Field = [label: string, value: ReactNode];
type Group = { title: string; fields: Field[]; finance?: boolean };
const unavailable = <span className="pd-unavailable">暂未接入</span>;
const pending = (labels: string[]): Field[] => labels.map(label => [label, unavailable]);
const financeLabels: Record<string, string> = { NOT_APPLICABLE: "暂无", UNINVOICED: "未开票", PENDING: "待处理", COMPLETED: "已处理", PARTIAL: "部分完成", INVOICED: "已开完", UNPAID: "未回款", PAID: "已收齐" };

export function ProjectDetailFields({ project: p, navigate, sourcePath, manageAll }: { project: Project; navigate: (path: string) => void; sourcePath: string; manageAll: boolean }) {
  const [selected, setSelected] = useState("全部");
  const quoteLink = <Button type="link" onClick={() => navigate(`/quotations/${p.project_id}`)}>查看报价记录</Button>;
  const financeLink = <Button type="link" onClick={() => navigate(`/projects/${p.project_id}/finance`)}>查看开票与回款</Button>;
  const definitions: Group[] = [
    { title: "项目识别", fields: [["项目编号", p.project_code], ["项目名称", p.project_name], ["主项目", p.parent ? `${p.parent.project_code} · ${p.parent.project_name}` : "—"], ["客户", p.customer_name], ["任务类型", <EnumTag domain="businessType" value={p.business_type} />], ["密级", <EnumTag domain="security" value={p.confidentiality_level} />], ["终端", p.terminal || "—"], ["项目标签", p.project_tag || "—"], ...(p.can_view_finance ? [["计价方式 / 单价", quoteLink] as Field] : [])] },
    { title: "项目角色", fields: [["PM", p.pm_name], ["代理 PM", p.deputy_pm_name || "—"], ["PA", p.pa_name || "—"], ["QA 负责人", p.qa_lead_name || "—"], ["带教 PM", p.mentor_pm_name || "—"], ["客户经理", p.customer_manager || "—"]] },
    { title: "生命周期与风险", fields: [["项目状态", <EnumTag domain="project" value={p.status} />], ["风险等级", riskLabel(p.risk_level)], ["开始日期", p.started_on], ["结束日期", p.ended_on], ["登记时间", formatDateTime(p.created_at)], ["更新时间", formatDateTime(p.updated_at)], ["关键进展", p.key_progress], ["备注", p.remarks]] },
    { title: "产量与出勤", fields: pending(["内部产量", "外部产量", "总产量", "人效", "内部工时", "外部工时"]) },
    { title: "成本与利润", finance: true, fields: pending(["出勤成本", "外部成本", "超额成本", "其他成本", "试标成本", "产值", "总成本", "利润", "利润率"]) },
    { title: "验收与回款", fields: [["验收情况", p.acceptance_summary || "尚无验收批次"], ["验收记录", <Button type="link" onClick={() => navigate(`/projects/${p.project_id}/acceptances`)}>查看分期验收</Button>], ...(p.can_view_finance ? [["开票状态", financeLabels[p.invoice_status] ?? "—"], ["回款状态", financeLabels[p.receipt_status] ?? "—"], ["开票与回款记录", financeLink]] as Field[] : [])] },
    { title: "客户侧标识", fields: pending(["腾讯项目编号", "字节项目 ID", "字节需求 ID", "字节子需求 ID", "字节子项目"]) },
    { title: "规则与经营", fields: pending(["能力要求", "规则版本"]) },
    { title: "文档与附件", fields: [["管理文档", safeLink(p.management_document_url) ? <a href={p.management_document_url} target="_blank" rel="noreferrer">打开管理文档</a> : "—"], ...pending(["激励方案"]) ] },
  ];
  const groups = definitions.filter(group => !group.finance || p.can_view_finance);
  return <section className="pd-section" aria-label="按分类查看">
    <header className="pd-section-heading"><div><small>项目详情</small><h2>按分类查看</h2></div><Button type="link" onClick={() => navigate(sourcePath)}>{manageAll ? "查看来源需求" : "查看需求快照"}</Button></header>
    <Tabs activeKey={selected} onChange={setSelected} size="small" items={["全部", ...groups.map(group => group.title)].map(title => ({ key: title, label: title }))} />
    <div className="pd-field-groups">{groups.filter(group => selected === "全部" || group.title === selected).map(group => <section className="pd-field-group" key={group.title} aria-label={group.title}>
      <h3>{group.title}</h3><dl className="pd-field-grid">{group.fields.map(([label, value]) => <div className="pd-field" key={label}><dt>{label}{label === "密级" && <Tooltip title="密级是资料标记，访问范围由权限管理决定。"><InfoCircleOutlined aria-label="密级说明" /></Tooltip>}</dt><dd>{value || "—"}</dd></div>)}</dl>
    </section>)}</div>
  </section>;
}

function riskLabel(value: string | null) {
  return ({ LOW: "低", MEDIUM: "中", HIGH: "高" } as Record<string, string>)[value ?? ""] ?? value ?? "—";
}
