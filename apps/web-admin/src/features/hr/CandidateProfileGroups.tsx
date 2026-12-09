import type { ReactNode } from "react";
import { Collapse, Descriptions, Space, Tag, Typography } from "antd";
import type { CandidateDetail } from "./api";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { spaLinkProps } from "../../shared/navigation/spaLink";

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

const ISO_DATETIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})$/;

function formatSourceRecordLabel(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) return "—";
  return value.startsWith("local-feishu-copy:") ? "历史副本记录" : "已关联飞书记录";
}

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
    if ("linked_record_ids" in item) {
      const ids = Array.isArray(item.linked_record_ids) ? item.linked_record_ids.filter(Boolean) : [];
      return ids.length ? `已关联 ${ids.length} 条记录` : "—";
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
  if (text === "true") return "是";
  if (text === "false") return "否";
  if (ISO_DATETIME_RE.test(text)) return formatDateTime(text);
  const href = /^https?:\/\//i.test(text) ? safeLink(text) : undefined;
  return href ? <Typography.Link href={href} target="_blank" rel="noopener noreferrer">{text}</Typography.Link> : text;
}

function isLinkField(value: unknown): boolean {
  if (typeof value === "string") return /^https?:\/\//i.test(value.trim());
  if (value && typeof value === "object" && !Array.isArray(value)) {
    const item = value as Record<string, unknown>;
    return (
      (typeof item.link === "string" && /^https?:\/\//i.test(item.link.trim())) ||
      (typeof item.url === "string" && /^https?:\/\//i.test(item.url.trim())) ||
      (typeof item.text === "string" && /^https?:\/\//i.test(item.text.trim()))
    );
  }
  return false;
}

export function CandidateProfileGroups({ groups, navigate }: { groups: CandidateDetail["detail_groups"]; navigate?: (path: string) => void }) {
  return <Collapse defaultActiveKey={groups.map(group => group.key)} items={groups.map(group => ({
    key: group.key,
    label: group.label,
    children: <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }}
      styles={{ label: { whiteSpace: "nowrap" } }}
      items={group.fields.map(field => {
        const isUrl = isLinkField(field.value);
        return {
          key: field.key,
          label: field.label,
          span: isUrl ? 3 : 1,
          children: field.redacted ? <Typography.Text type="secondary">无查看权限</Typography.Text> : <Space orientation="vertical" size={2}>
            <Space size={6} wrap>
              <span>
                {field.key === "person_link" && typeof field.value === "number" && Number.isInteger(field.value) && field.value > 0
                  ? <Typography.Link {...spaLinkProps(`/people/${field.value}`, navigate)}>查看人员主库</Typography.Link>
                  : field.key === "source_record_id"
                    ? formatSourceRecordLabel(field.value)
                    : profileValue(field.value)}
              </span>
              {field.key === "source_subsidy_days" && <Tag style={{ marginInlineEnd: 0 }}>来源记录</Tag>}
            </Space>
            {field.source_field && JSON.stringify(field.source_value ?? null) !== JSON.stringify(field.value ?? null) &&
              <Typography.Text type="secondary">来源原值 {profileValue(field.source_value)}</Typography.Text>}
          </Space>,
        };
      })} />,
  }))} />;
}

export function CandidateProfileValue({ value }: { value: unknown }) {
  return profileValue(value);
}
