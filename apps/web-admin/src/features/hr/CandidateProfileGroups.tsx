import type { ReactNode } from "react";
import { Collapse, Descriptions, Space, Tag, Typography } from "antd";
import type { CandidateDetail } from "./api";

function safeLink(value: string) {
  try {
    const url = new URL(value, window.location.origin);
    return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : undefined;
  } catch {
    return undefined;
  }
}

const summaryLabels: Record<string, string> = {
  hiring_intent: "入职意愿", account: "企业账号", contract: "合同签署",
  materials: "入职资料", registration: "主库建档", linked_record_ids: "关联记录",
};
const statusLabels: Record<string, string> = {
  PENDING: "待确认", CONFIRMED: "确认入职", DECLINED: "不入职", pending: "待办理", created: "已创建",
  activated: "已激活", unknown: "待核对", unsigned: "未签署", signed: "已签署",
  UNLINKED: "待关联", REVIEW: "待核对", SUBMITTED: "已提交", INCOMPLETE: "资料不全", COMPLETE: "资料完整",
};

function profileValue(value: unknown): ReactNode {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (Array.isArray(value)) return value.length ? <Space wrap>{value.map((item, index) =>
    <span key={index}>{profileValue(item)}</span>)}</Space> : "—";
  if (typeof value === "object") {
    const item = value as Record<string, unknown>;
    if (typeof item.download_path === "string" && /^\/api\/v1\/hr\/candidates\/\d+\/attachments\/(resume_attachment|minor_certificate|written_test)\/[a-f0-9]{64}$/.test(item.download_path)) {
      return <Typography.Link href={item.download_path}>{String(item.name || "下载附件")}</Typography.Link>;
    }
    if (typeof item.name === "string") return item.name;
    if (typeof item.text === "string") {
      const href = typeof item.link === "string" ? safeLink(item.link) : undefined;
      return href ? <Typography.Link href={href} target="_blank" rel="noopener noreferrer">{item.text}</Typography.Link> : item.text;
    }
    return <Space orientation="vertical" size={0}>{Object.entries(item).map(([key, entry]) =>
      <span key={key}>{summaryLabels[key] ?? key}{" "}{typeof entry === "string" ? statusLabels[entry] ?? entry : profileValue(entry)}</span>)}</Space>;
  }
  const text = String(value);
  const href = /^https?:\/\//i.test(text) ? safeLink(text) : undefined;
  return href ? <Typography.Link href={href} target="_blank" rel="noopener noreferrer">{text}</Typography.Link> : text;
}

export function CandidateProfileGroups({ groups }: { groups: CandidateDetail["detail_groups"] }) {
  return <Collapse defaultActiveKey={groups.map(group => group.key)} items={groups.map(group => ({
    key: group.key,
    label: group.label,
    children: <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={group.fields.map(field => ({
      key: field.key,
      label: field.label,
      children: field.redacted ? <Typography.Text type="secondary">无查看权限</Typography.Text> : <Space orientation="vertical" size={0}>
        {field.key === "person_link" && typeof field.value === "number" && Number.isInteger(field.value) && field.value > 0
          ? <Typography.Link href={`/people/${field.value}`}>查看人员主库</Typography.Link> : profileValue(field.value)}
        {field.source_field && JSON.stringify(field.source_value ?? null) !== JSON.stringify(field.value ?? null) &&
          <Typography.Text type="secondary">来源原值 {profileValue(field.source_value)}</Typography.Text>}
        {field.key === "source_subsidy_days" && <Tag>来源记录</Tag>}
      </Space>,
    }))} />,
  }))} />;
}

export function CandidateProfileValue({ value }: { value: unknown }) {
  return profileValue(value);
}
