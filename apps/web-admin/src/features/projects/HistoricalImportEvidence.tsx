import { Alert, Descriptions, Typography } from "antd";
import type { Project } from "./api";
import { safeLink } from "./fieldDefinitions";

export function HistoricalImportEvidence({ metadata }: { metadata: Project["historical_import_metadata"] }) {
  const value = (key: string) => typeof metadata?.[key] === "string" ? String(metadata[key]) : "";
  const url = value("source_url");
  return <section aria-label="历史导入来源">
    <Typography.Title level={4}>历史项目导入</Typography.Title>
    <Descriptions items={[
      { key: "code", label: "原项目编号", children: value("original_project_code") || "—" },
      { key: "row", label: "源行键", children: value("row_key") || "—" },
      { key: "batch", label: "导入批次", children: String(metadata?.batch_id ?? "—") },
      { key: "source", label: "源记录", children: safeLink(url) ? <Typography.Link href={url} target="_blank" rel="noreferrer">{value("source_label") || "查看源记录"}</Typography.Link> : value("source_label") || "—" },
    ]} />
    <Alert type="info" title="历史资料未提供" description="保留源编号导入；立项申请、试标和报价审批资料未提供。当前状态不代表这些历史流程已经完成。" />
  </section>;
}
