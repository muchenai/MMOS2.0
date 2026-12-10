import type { ReactNode } from "react";
import { Space, Tabs, Tag, Typography } from "antd";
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
const ATTACHMENT_PATH_RE =
  /^\/api\/v1\/hr\/candidates\/\d+\/attachments\/(resume_attachment|minor_certificate|written_test)\/[a-f0-9]{64}$/;

const HIGHLIGHT_FIELD_KEYS = new Set([
  "employee_no",
  "recruitment_number",
  "phone",
  "role",
  "project",
  "arrival_date",
  "training_result",
  "training_stage",
  "first_day_status",
  "subsidy_days",
  "subsidy_amount",
  "source_subsidy_days",
  "onboarding_status",
  "person_link",
  "source_salary",
  "source_employment_status",
  "source_hire_date",
]);

function formatSourceRecordLabel(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) return "—";
  return value.startsWith("local-feishu-copy:") ? "历史副本记录" : "已关联飞书记录";
}

function profileValue(value: unknown): ReactNode {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (Array.isArray(value)) {
    return value.length ? (
      <Space wrap>
        {value.map((item, index) => (
          <span key={index}>{profileValue(item)}</span>
        ))}
      </Space>
    ) : (
      "—"
    );
  }
  if (typeof value === "object") {
    const item = value as Record<string, unknown>;
    if (typeof item.download_path === "string" && ATTACHMENT_PATH_RE.test(item.download_path)) {
      return <Typography.Link href={item.download_path}>{String(item.name || "下载附件")}</Typography.Link>;
    }
    if ("linked_record_ids" in item) {
      const ids = Array.isArray(item.linked_record_ids) ? item.linked_record_ids.filter(Boolean) : [];
      return ids.length ? `已关联 ${ids.length} 条记录` : "—";
    }
    if (typeof item.name === "string") return item.name;
    if (typeof item.text === "string") {
      const href = typeof item.link === "string" ? safeLink(item.link) : undefined;
      return href ? (
        <Typography.Link href={href} target="_blank" rel="noopener noreferrer">
          {item.text}
        </Typography.Link>
      ) : (
        item.text
      );
    }
    return (
      <Space orientation="vertical" size={0}>
        {Object.entries(item).map(([key, entry]) => (
          <span key={key}>
            {summaryLabels[key] ?? key}{" "}
            {typeof entry === "string" ? statusLabels[entry] ?? entry : profileValue(entry)}
          </span>
        ))}
      </Space>
    );
  }
  const text = String(value);
  if (text === "true") return "是";
  if (text === "false") return "否";
  if (ISO_DATETIME_RE.test(text)) return formatDateTime(text);
  const href = /^https?:\/\//i.test(text) ? safeLink(text) : undefined;
  return href ? (
    <Typography.Link href={href} target="_blank" rel="noopener noreferrer">
      {text}
    </Typography.Link>
  ) : (
    text
  );
}

function isLinkField(value: unknown): boolean {
  if (typeof value === "string") return /^https?:\/\//i.test(value.trim());
  if (value && typeof value === "object" && !Array.isArray(value)) {
    const item = value as Record<string, unknown>;
    return (
      (typeof item.link === "string" && /^https?:\/\//i.test(item.link.trim())) ||
      (typeof item.url === "string" && /^https?:\/\//i.test(item.url.trim())) ||
      (typeof item.text === "string" && /^https?:\/\//i.test(item.text.trim())) ||
      (typeof item.download_path === "string" && ATTACHMENT_PATH_RE.test(item.download_path))
    );
  }
  return false;
}

function isWideField(value: unknown): boolean {
  if (isLinkField(value)) return true;
  if (Array.isArray(value)) {
    return value.some(isLinkField);
  }
  if (value && typeof value === "object") {
    const item = value as Record<string, unknown>;
    return (
      !("name" in item) &&
      !("text" in item) &&
      !("linked_record_ids" in item) &&
      Object.keys(item).length >= 3
    );
  }
  return typeof value === "string" && value.length > 90;
}

type DetailGroup = CandidateDetail["detail_groups"][number];

const KNOWN_GROUP_KEYS = new Set([
  "basic",
  "application",
  "training",
  "onboarding",
  "education",
  "ability",
  "recruitment",
]);

const BASIC_PRIORITY_ORDER: Record<string, number> = {
  name: 0,
  phone: 1,
  recruitment_number: 2,
  employee_no: 3,
};

const BASIC_TECHNICAL_ORDER: Record<string, number> = {
  source_phone_check: 100,
  source_phone_valid: 101,
  source_created_date: 102,
  source_created_at: 103,
  source_system: 104,
  source_record_id: 105,
  source_key: 106,
};

function orderGroupFields(groupKey: string, fields: DetailGroup["fields"]) {
  if (groupKey !== "basic") return fields;
  return fields
    .map((field, index) => ({
      field,
      index,
      rank:
        BASIC_PRIORITY_ORDER[field.key] ??
        BASIC_TECHNICAL_ORDER[field.key] ??
        50,
    }))
    .sort((a, b) => a.rank - b.rank || a.index - b.index)
    .map((item) => item.field);
}

function renderGroupSection(group: DetailGroup, navigate?: (path: string) => void) {
  const orderedFields = orderGroupFields(group.key, group.fields);
  return (
    <section className="cd-section" key={group.key} aria-label={group.label}>
      <div className="cd-section-heading">
        <h3>{group.label}</h3>
      </div>
      <dl className="cd-field-grid">
        {orderedFields.map((field) => {
          const isWide = isWideField(field.value);
          const isHighlighted = !field.redacted && HIGHLIGHT_FIELD_KEYS.has(field.key);
          const classes = ["cd-field", isWide ? "cd-field--wide" : ""].filter(Boolean).join(" ");
          const renderedValue =
            field.key === "person_link" &&
            typeof field.value === "number" &&
            Number.isInteger(field.value) &&
            field.value > 0 ? (
              <Typography.Link {...spaLinkProps(`/people/${field.value}`, navigate)}>
                查看人员主库
              </Typography.Link>
            ) : field.key === "source_record_id" ? (
              formatSourceRecordLabel(field.value)
            ) : (
              profileValue(field.value)
            );
          return (
            <div className={classes} key={field.key}>
              <dt>
                <span className="cd-field-label">{field.label}</span>
                {field.source_field && (
                  <span className="cd-field-source-badge">来源于飞书</span>
                )}
              </dt>
              <dd>
                {field.redacted ? (
                  <Typography.Text type="secondary">无查看权限</Typography.Text>
                ) : (
                  <div className="cd-field-value-row">
                    <span className={isHighlighted ? "cd-value-highlight" : undefined}>
                      {renderedValue}
                    </span>
                    {field.source_field &&
                      JSON.stringify(field.source_value ?? null) !==
                        JSON.stringify(field.value ?? null) && (
                        <Tag className="cd-field-source-original">
                          飞书原表：{profileValue(field.source_value)}
                        </Tag>
                      )}
                  </div>
                )}
              </dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}

export function CandidateProfileGroups({
  groups,
  navigate,
  activeTab,
  onTabChange,
  trainingContent,
}: {
  groups: CandidateDetail["detail_groups"];
  navigate?: (path: string) => void;
  activeTab: string;
  onTabChange: (key: string) => void;
  trainingContent?: ReactNode;
}) {
  const byKey = new Map(groups.map((group) => [group.key, group]));
  const pickGroups = (...keys: string[]) =>
    keys.map((key) => byKey.get(key)).filter((item): item is DetailGroup => Boolean(item));

  const basicGroups = pickGroups("basic");
  const applicationGroups = pickGroups("application");
  const trainingGroups = pickGroups("training");
  const onboardingGroups = pickGroups("onboarding");
  const backgroundGroups = pickGroups("education", "ability");
  const recruitmentGroups = pickGroups("recruitment");
  const extraGroups = groups.filter((group) => !KNOWN_GROUP_KEYS.has(group.key));

  const tabDefs: { key: string; label: string; content: ReactNode }[] = [
    {
      key: "basic",
      label: "基础信息",
      content:
        basicGroups.length > 0 ? (
          <div className="cd-tab-stack">
            {basicGroups.map((group) => renderGroupSection(group, navigate))}
          </div>
        ) : (
          <Typography.Text type="secondary">暂无基础信息</Typography.Text>
        ),
    },
    {
      key: "application",
      label: "应聘与项目",
      content:
        applicationGroups.length > 0 ? (
          <div className="cd-tab-stack">
            {applicationGroups.map((group) => renderGroupSection(group, navigate))}
          </div>
        ) : (
          <Typography.Text type="secondary">暂无应聘与项目信息</Typography.Text>
        ),
    },
    {
      key: "training",
      label: "培训与评定",
      content: (
        <div className="cd-tab-stack">
          {trainingContent}
          {trainingGroups.map((group) => renderGroupSection(group, navigate))}
        </div>
      ),
    },
    {
      key: "onboarding",
      label: "入职与建档",
      content:
        onboardingGroups.length > 0 ? (
          <div className="cd-tab-stack">
            {onboardingGroups.map((group) => renderGroupSection(group, navigate))}
          </div>
        ) : (
          <Typography.Text type="secondary">暂无入职与建档信息</Typography.Text>
        ),
    },
    {
      key: "background",
      label: "教育与能力",
      content:
        backgroundGroups.length > 0 ? (
          <div className="cd-tab-stack">
            {backgroundGroups.map((group) => renderGroupSection(group, navigate))}
          </div>
        ) : (
          <Typography.Text type="secondary">暂无教育与能力信息</Typography.Text>
        ),
    },
    {
      key: "recruitment",
      label: "招聘跟进",
      content:
        recruitmentGroups.length > 0 ? (
          <div className="cd-tab-stack">
            {recruitmentGroups.map((group) => renderGroupSection(group, navigate))}
          </div>
        ) : (
          <Typography.Text type="secondary">暂无招聘跟进信息</Typography.Text>
        ),
    },
    ...extraGroups.map((group) => ({
      key: `group:${group.key}`,
      label: group.label,
      content: renderGroupSection(group, navigate),
    })),
  ];

  const resolvedKey = tabDefs.some((tab) => tab.key === activeTab) ? activeTab : "basic";
  const activeDef = tabDefs.find((tab) => tab.key === resolvedKey) ?? tabDefs[0];

  return (
    <section className="cd-content" aria-label="候选人详情页签">
      <div className="cd-category-navigation">
        <Tabs
          className="cd-category-tabs"
          type="card"
          size="small"
          activeKey={resolvedKey}
          onChange={onTabChange}
          items={tabDefs.map(({ key, label }) => ({ key, label }))}
        />
      </div>
      <div className="cd-tab-body">{activeDef.content}</div>
    </section>
  );
}

export function CandidateProfileValue({ value }: { value: unknown }) {
  return profileValue(value);
}
