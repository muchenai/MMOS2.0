import { Descriptions, Space, Tag, Typography } from "antd";
import { formatDateTime } from "../../shared/presentation/dateTime";
import type { Quote } from "./api";

export function QuotationSigningDetails({ quote }: { quote: Quote }) {
  if (quote.signing_required_at_review == null) return null;
  if (!quote.signing_required_at_review) return null;
  const previewable = ["image/png", "image/jpeg", "image/webp", "application/pdf"].includes(quote.signing_file_content_type || "");
  return <section className="stage-detail-section quotation-signing-details" aria-label="签单审核记录">
    <h2>签单审核记录</h2>
    <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[
      { key: "aidp", label: "AIDP项目ID", children: quote.aidp_project_id || "未填写" },
      { key: "sub", label: "AIDP子项目ID", children: quote.aidp_subproject_id || "未填写" },
      { key: "result", label: "确认结果", children: <Tag color={quote.signing_confirmation_result === "CONFIRMED" ? "success" : "default"}>{quote.signing_confirmation_result === "CONFIRMED" ? "已确认" : "未确认"}</Tag> },
      { key: "at", label: "确认时间（北京时间）", children: formatDateTime(quote.signing_confirmed_at) },
      { key: "file", label: "签单凭证", span: 2, children: quote.signing_file_id ? <Space wrap>
        <Typography.Link href={`/api/v1/integrations/files/${quote.signing_file_id}/download`} target="_blank" rel="noreferrer">{quote.signing_file_name || "下载凭证"}</Typography.Link>
        {previewable && <Typography.Link href={`/api/v1/integrations/files/${quote.signing_file_id}/preview`} target="_blank" rel="noreferrer">预览凭证</Typography.Link>}
      </Space> : "未记录" },
    ]} />
  </section>;
}
