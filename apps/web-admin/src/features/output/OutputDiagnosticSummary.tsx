import { Alert, Descriptions, Tag } from "antd";
import { diagnosticCategories } from "./diagnostics";
import type { Schema } from "../projects/api";

export function OutputDiagnosticSummary({ detail }: { detail: Schema["OutputJobDetail"] }) {
  const diagnostics = detail.diagnostics;
  if (!diagnostics || diagnostics.evidence_status === "LEGACY") {
    return diagnostics || detail.error_count > 0 ? <Alert className="output-job-alert" showIcon type="info" title="历史任务未保存完整行级证据，无法还原准确行号及全部字段问题。" /> : null;
  }
  if (diagnostics.evidence_status === "NOT_READ") return <Alert className="output-job-alert" showIcon type="info" title="尚未读取到行数据" />;
  const skipLabels: Record<string, string> = {
    non_data_note: "说明行", other_project: "其他项目", outside_trial_scope: "试标范围外", outside_date_range: "同步范围外",
  };
  return <section aria-label="同步统计" className="output-diagnostic-summary">
    <Descriptions size="small" column={{ xs: 2, md: 3 }} items={[
      { key: "source", label: "来源记录", children: diagnostics.source_row_count ?? "未记录" },
      { key: "candidate", label: "候选记录", children: diagnostics.candidate_row_count ?? "未记录" },
      { key: "accepted", label: "通过校验", children: diagnostics.accepted_row_count ?? "未记录" },
      { key: "failed", label: "异常记录", children: diagnostics.failed_row_count ?? "未记录" },
      { key: "skipped", label: "跳过记录", children: diagnostics.skipped_row_count ?? "未记录" },
      { key: "issues", label: "字段问题", children: diagnostics.issue_count ?? "未记录" },
    ]} />
    {diagnostics.issue_count != null && diagnostics.issue_count > 0 && <p>{diagnostics.failed_row_count ?? detail.error_count} 条异常记录，共 {diagnostics.issue_count} 项问题</p>}
    <div className="output-diagnostic-totals">
      {(diagnostics.categories || []).map(item => <Tag key={item.category}>{diagnosticCategories[item.category] || item.category} {item.count}</Tag>)}
      {(diagnostics.skip_reasons || []).map(item => <span key={item.code}>{skipLabels[item.code] || "其他跳过原因"} {item.count}</span>)}
    </div>
  </section>;
}
