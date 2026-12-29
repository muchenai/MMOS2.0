import { contactNames, customerTypeLabel } from "../projects/customerContactDefinitions";
import type { ReactNode } from "react";
import { Typography } from "antd";
import { ValueTag } from "@mmos/ui";
import { safeLink } from "../projects/fieldDefinitions";
import { roleDisplay } from "../projects/applicationFieldDefinitions";
import { QUOTED_EFFICIENCY_LABEL, quotedEfficiencyText } from "../../shared/presentation/quotedEfficiency";

const labels: Record<string, string> = { project_name: "项目名称", name: "需求名称", customer_name: "客户", customer_id: "客户编号", customer_type: "客户类型", customer_poc: "客户POC", customer_pm: "客户PM", resource_bp: "资源BP", task_type: "任务类型", start_date: "起始日期", terminal: "终端", security_level: "密级", pa: "PA", qa_lead: "QA 负责人", deputy_pm: "代理 PM", mentor_pm: "带教 PM", risk_level: "风险等级", project_tag: "项目标记", purpose: "创建用途", pm_name: "PM" };
// The quote snapshot carries quoted_efficiency only when it was filled in.
const quotationLabels = { pricing_method: "计价方式", unit_price: "单价（CNY）", quoted_efficiency: QUOTED_EFFICIENCY_LABEL, project_plan: "项目计划", theoretical_output: "理论产值", profit_url: "理论利润测算表", profit_file_id: "理论利润测算表附件" };
const quoteKeys = ["pricing_method", "unit_price", "quoted_efficiency"];
const proseKeys = ["project_plan", "theoretical_output", "purpose"];
const attachmentKeys = ["profit_url", "profit_file_id"];
const peopleKeys = ["pm_name", "pa", "qa_lead", "deputy_pm", "mentor_pm"];
const specialized = [...quoteKeys, ...proseKeys, ...attachmentKeys];

export type ReviewFact = { key: string; label: string; value: ReactNode; wide?: boolean };
export function ReviewFacts({ title, fields }: { title: string; fields: ReviewFact[] }) {
  if (!fields.length) return null;
  return <section className="review-fact-group"><h3>{title}</h3><dl className="review-facts">{fields.map(field => <div key={field.key} className={field.wide ? "review-fact--wide" : undefined}><dt>{field.label}</dt><dd>{field.value}</dd></div>)}</dl></section>;
}

export function SubmissionDetails({ snapshot, quotation }: { snapshot: Record<string, unknown>; quotation: boolean }) {
  const fieldLabels: Record<string, string> = { ...labels, ...(quotation ? quotationLabels : {}) };
  const value = (key: string, item: unknown) => {
    if (key === "customer_type") return customerTypeLabel(item);
    if (["customer_poc", "customer_pm", "resource_bp"].includes(key)) return contactNames(item);
    if (key === "profit_url" && typeof item === "string" && safeLink(item)) return <Typography.Link href={item} target="_blank" rel="noopener noreferrer">查看测算表</Typography.Link>;
    if (key === "profit_file_id" && item != null) return <span className="review-identifier">已关联附件 #{String(item)}</span>;
    if (key === "task_type" || key === "security_level") return <ValueTag label={String(item || "—")} detail={key === "security_level" ? "密级仅作标记，不控制访问权限" : String(item || "")} />;
    if (key === "unit_price") return <span className="review-number">{String(item ?? "—")}</span>;
    if (key === "quoted_efficiency") return <span className="review-number">{quotedEfficiencyText(item as string | null)}</span>;
    if (key === "customer_id") return <span className="review-identifier">{String(item ?? "—")}</span>;
    return String(item ?? "—");
  };
  const displayed = { ...snapshot, ...Object.fromEntries((["pa", "qa_lead"] as const)
    .filter(role => [role, `${role}_ids`, `${role}_people`, `${role}_name`].some(key => Object.hasOwn(snapshot, key)))
    .map(role => [role, roleDisplay(snapshot, role)])) };
  const fields = Object.entries(displayed).filter(([key]) => key in fieldLabels).map(([key, item]) => ({ key, label: fieldLabels[key], value: value(key, item), wide: ["project_name", "name", ...proseKeys, ...attachmentKeys].includes(key) }));
  const take = (keys: string[]) => fields.filter(field => keys.includes(field.key));
  return <>
    <ReviewFacts title="报价与计价" fields={take(quoteKeys)} />
    <ReviewFacts title="业务信息" fields={fields.filter(field => !specialized.includes(field.key) && !peopleKeys.includes(field.key)).concat(take(peopleKeys))} />
    <ReviewFacts title="交付说明" fields={take(proseKeys)} />
    <ReviewFacts title="附件与参考资料" fields={take(attachmentKeys)} />
  </>;
}
