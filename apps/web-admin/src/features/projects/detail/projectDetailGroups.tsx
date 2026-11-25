import type { ReactNode } from "react";
import { Button } from "antd";
import {
  BarChartOutlined, DollarOutlined, FileTextOutlined, FolderOpenOutlined,
  IdcardOutlined, LinkOutlined, SafetyCertificateOutlined, ScheduleOutlined, TeamOutlined,
} from "@ant-design/icons";
import { ValueTag } from "@mmos/ui";
import type { Project } from "../api";
import { EnumTag } from "../../../shared/presentation/EnumTag";
import { formatDateTime } from "../../../shared/presentation/dateTime";

export type DetailField = { label: string; value: ReactNode; wide?: boolean };
export type DetailGroup = { title: string; icon: ReactNode; fields: DetailField[]; kind?: "people" | "metrics" | "signing"; wide?: boolean };
export const unfilled = <span className="pd-empty">未填写</span>;
const text = (value: string | null | undefined) => value?.trim() ? value : unfilled;
const field = (label: string, value: ReactNode, wide = false): DetailField => ({ label, value, wide });
const financeLabels: Record<string, string> = { NOT_APPLICABLE: "暂无", UNINVOICED: "未开票", PENDING: "待处理", COMPLETED: "已处理", PARTIAL: "部分完成", INVOICED: "已开完", UNPAID: "未回款", PAID: "已收齐" };
function financeTag(value: string) {
  const tone = ["COMPLETED", "INVOICED", "PAID"].includes(value) ? "success" : ["PARTIAL", "PENDING"].includes(value) ? "attention" : "neutral";
  return <ValueTag label={financeLabels[value] ?? "—"} tone={tone} />;
}
export function projectRisk(value: string | null) {
  if (!value) return unfilled;
  const level = ({ LOW: "低", MEDIUM: "中", HIGH: "高" } as Record<string, string>)[value] ?? value;
  return <ValueTag label={level} tone={level === "高" ? "error" : level === "中" ? "attention" : level === "低" ? "success" : "neutral"} />;
}

/** Display projection only: retains the original fields, routes and finance gate. */
export function projectDetailGroups(p: Project, navigate: (path: string) => void, canViewOperating = p.can_view_finance): DetailGroup[] {
  const pricingSummary = p.quotation_summary;
  const pricingMethod = pricingSummary ? pricingSummary.pricing_method ?? "未报价" : "—";
  const unitPrice = pricingSummary ? pricingSummary.unit_price ?? "未报价" : "—";
  return [
    { title: "基本信息", icon: <IdcardOutlined />, fields: [
      field("项目编号", p.project_code), field("项目名称", text(p.project_name)),
      field("需求 ID", p.requirement_code || "—"),
      ...(p.parent ? [field("主项目", p.parent.project_id != null
        ? <Button type="link" onClick={() => navigate(`/projects/${p.parent?.project_id}`)}>{p.parent.project_code} · {p.parent.project_name}</Button>
        : `${p.parent.project_code} · ${p.parent.project_name}`)] : []),
      field("客户", text(p.customer_name)), field("任务类型", <EnumTag domain="businessType" value={p.business_type} />),
      field("密级", p.confidentiality_level ? <EnumTag domain="security" value={p.confidentiality_level} /> : unfilled),
      field("终端", text(p.terminal)), field("项目标签", text(p.project_tag)),
      ...(p.can_view_finance ? [field("计价方式", pricingMethod), field("单价（元）", unitPrice)] : []),
    ] },
    { title: "项目人员", icon: <TeamOutlined />, kind: "people", wide: true, fields: [] },
    { title: "招聘", icon: <TeamOutlined />, wide: true, fields: [] },
    { title: "生命周期与风险", icon: <ScheduleOutlined />, wide: true, fields: [
      field("项目状态", <EnumTag domain="project" value={p.status} />), field("风险等级", projectRisk(p.risk_level)),
      field("开始日期", text(p.started_on)), field("结束日期", text(p.ended_on)),
      field("登记时间", formatDateTime(p.created_at)), field("更新时间", formatDateTime(p.updated_at)),
      field("关键进展", text(p.key_progress), true), field("备注", text(p.remarks), true),
    ] },
    { title: "产量与出勤", icon: <BarChartOutlined />, kind: "metrics", fields: [] },
    ...(canViewOperating ? [{ title: "成本与利润", icon: <DollarOutlined />, kind: "metrics" as const, fields: [] }] : []),
    { title: "验收与回款", icon: <SafetyCertificateOutlined />, fields: [
      field("验收情况", p.acceptance_summary || "尚无验收批次"),
      field("验收记录", <Button type="link" icon={<FileTextOutlined aria-hidden />} onClick={() => navigate(`/projects/${p.project_id}/acceptances`)}>查看分期验收</Button>),
      ...(p.can_view_finance ? [field("开票状态", financeTag(p.invoice_status)), field("回款状态", financeTag(p.receipt_status)),
        field("开票与回款记录", <Button type="link" icon={<FileTextOutlined aria-hidden />} onClick={() => navigate(`/projects/${p.project_id}/finance`)}>查看开票与回款</Button>)] : []),
    ] },
    { title: "客户标识与签单", icon: <LinkOutlined />, kind: "signing", fields: [] },
    { title: "规则与经营", icon: <FileTextOutlined />, fields: [] },
    { title: "文档与附件", icon: <FolderOpenOutlined />, fields: [] },
  ];
}
