import { Typography } from "antd";
import { formatDateTime } from "./dateTime";

export function DateTimeValue({ value }: { value: string | null | undefined }) {
  const label = formatDateTime(value);
  return label === "—" ? <Typography.Text type="secondary">—</Typography.Text> : <time dateTime={value ?? undefined}>{label}</time>;
}

export function CodeValue({ value }: { value: string | number | null | undefined }) {
  if (value == null) return <Typography.Text type="secondary">—</Typography.Text>;
  const text = String(value).trim();
  if (!text || text === "—" || text === "-") return <Typography.Text type="secondary">—</Typography.Text>;
  return <Typography.Text className="erp-code-value" copyable={{ text, tooltips: ["复制编号", "已复制"] }}>{text}</Typography.Text>;
}
