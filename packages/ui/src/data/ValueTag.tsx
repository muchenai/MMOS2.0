import { Tag, Tooltip, Typography } from "antd";

export type ValueTone = "neutral" | "processing" | "attention" | "success" | "error" | "purple" | "cyan";

const colors: Record<ValueTone, string> = {
  purple: "purple",
  cyan: "cyan",
  neutral: "default",
  processing: "processing",
  attention: "warning",
  success: "success",
  error: "error",
};

export function ValueTag({ label, tone = "neutral", detail }: {
  label: string;
  tone?: ValueTone;
  detail?: string;
}) {
  if (label === "—") return <Typography.Text type="secondary">—</Typography.Text>;
  const tag = <Tag className="erp-value-tag" color={colors[tone]}>{label}</Tag>;
  return detail ? <Tooltip title={detail}>{tag}</Tooltip> : tag;
}
