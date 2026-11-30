import { Alert, Descriptions, Typography } from "antd";
import type { Project } from "./api";
import { safeLink } from "./fieldDefinitions";

export function HistoricalImportEvidence({ metadata, compact = false }: { metadata: Project["historical_import_metadata"]; compact?: boolean }) {
  const value = (key: string) => typeof metadata?.[key] === "string" ? String(metadata[key]) : "";
  const url = value("source_url");
  const fields = [
    { key: "code", label: "原项目编号", children: value("original_project_code") },
    { key: "row", label: "源行键", children: value("row_key") },
    { key: "batch", label: "导入批次", children: String(metadata?.batch_id ?? "") },
    { key: "source", label: "源记录", children: safeLink(url) ? <Typography.Link href={url} target="_blank" rel="noreferrer">{value("source_label") || "查看源记录"}</Typography.Link> : value("source_label") },
  ];
  const items = compact ? fields.filter(field => field.children) : fields.map(field => ({ ...field, children: field.children || "—" }));
  return <section aria-label="历史导入来源">
    <Typography.Title level={4}>历史项目导入</Typography.Title>
    {items.length > 0 && <Descriptions size={compact ? "small" : undefined} column={compact ? 1 : undefined} items={items} />}
    {compact ? <p className="pd-history-note">立项、试标及报价审批资料未提供，历史流程完成情况无法核实。</p> :
      <Alert type="info" title="历史资料未提供" description="缺少立项、试标及报价审批资料；当前状态不代表历史流程已完成。" />}
  </section>;
}
