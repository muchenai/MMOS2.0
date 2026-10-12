import { requirementGroups, safeLink } from "./fieldDefinitions";

type RecognitionValue = string | number | boolean;
export type RecognizedRequirement = {
  customerName: string;
  fields: Record<string, RecognitionValue>;
  warnings?: string[];
};

const aliases: Record<string, string> = {
  需求ID: "requirement_code", 需求id: "requirement_code", "需求 ID": "requirement_code",
  需求编号: "requirement_code", "Requirement ID": "requirement_code",
  项目名称: "name", 项目名: "name", 需求名称: "name",
  客户: "customerName", 客户名称: "customerName", 甲方: "customerName",
  任务类型: "business_type", 项目类型: "business_type",
  计价: "pricing_method", 结算模式: "pricing_method",
  密级: "confidentiality_level", 项目密级: "confidentiality_level", 数据密级要求: "confidentiality_level",
  规则文档链接: "rule_document_url", 文档链接: "rule_document_url", 项目规则: "rule_document_url",
  垂类知识: "domain_knowledge", 语言能力: "languages", 平台工具能力: "tool_capabilities",
  抢单截止时间: "claim_deadline", 要求描述: "personnel_profile", 人力要求: "personnel_profile",
  认领截止日期: "claim_deadline", 需求截止日期: "expires_at",
  标采人力需求: "headcount", 需求人力量级: "headcount", 人力等级: "personnel_level",
  工作地点要求: "expected_city", 资源使用周期: "resource_period",
  目标人效: "target_efficiency", 目标准确率: "target_accuracy", 标采要求准确率: "target_accuracy", 准确率要求: "target_accuracy",
  是否接受兼职作业: "accepts_part_time", 是否接受兼职: "accepts_part_time",
  每日工作时长: "daily_hours", 出勤安排: "daily_hours",
  项目id: "project_id", 项目ID: "project_id",
  期望资源到位日期: "arrival_date", 期望人员到岗时间: "arrival_date",
  专业: "profile_part", 院校等级: "profile_part", 学历学位要求: "profile_part", 性别要求: "profile_part", 年龄段要求: "profile_part",
  // These delimit source sections but are not ERP requirement fields.
  试标考试时间: "unmapped", 试标截止时间: "unmapped", 试标要求: "unmapped", 试标反馈: "unmapped",
  注意事项: "unmapped", 业务要求: "unmapped", 试标量级: "unmapped", 试标数据: "unmapped",
  试标规则及注意事项: "unmapped", 服务周期: "unmapped", 预估数据量: "unmapped",
};
const definitions = requirementGroups.flatMap((group) => group.fields);
for (const field of definitions) aliases[field.label] = field.name;
const labels = Object.keys(aliases).sort((a, b) => b.length - a.length)
  .map((label) => label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
const aliasLookup = Object.fromEntries(Object.entries(aliases).map(([label, key]) => [label.toLowerCase(), key]));

function dateValue(value: string): string | undefined {
  const match = /^(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})(?:日|号)?(?:\s+\d{1,2}[:：]\d{2})?$/.exec(value);
  if (!match) return undefined;
  const [year, month, day] = match.slice(1).map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  if (date.getUTCFullYear() !== year || date.getUTCMonth() + 1 !== month || date.getUTCDate() !== day) return undefined;
  return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}
function deadlineValue(value: string): string | undefined {
  const match = /^(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}(?:日|号)?)\s+(\d{1,2})(?:[:：](\d{2})|时)$/.exec(value);
  if (!match) return undefined;
  const date = dateValue(match[1]);
  const hour = Number(match[2]), minute = Number(match[3] ?? 0);
  if (!date || hour > 23 || minute > 59) return undefined;
  return `${date}T${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}:00+08:00`;
}
function typedValue(key: string, raw: string): RecognitionValue | undefined {
  const value = raw.trim();
  if (!value) return undefined;
  if (key === "requirement_code") return value.length <= 64 && /^[A-Za-z0-9][A-Za-z0-9-]*$/.test(value) ? value : undefined;
  const field = definitions.find((item) => item.name === key);
  if (!field || (field.max && value.length > field.max)) return undefined;
  if (field.kind === "select") {
    const normalized = ({ 包人月: "包月", 包人天: "包天", 包人时: "包时" } as Record<string, string>)[value] ?? value;
    return field.options?.some((option) => option.value === normalized) ? normalized : undefined;
  }
  if (field.kind === "date") return dateValue(value);
  if (field.kind === "datetime") return deadlineValue(value);
  if (field.kind === "number") {
    const match = /^(\d+)\s*人?$/.exec(value);
    const number = match ? Number(match[1]) : NaN;
    return Number.isSafeInteger(number) && number > 0 && number <= 2147483647 ? number : undefined;
  }
  if (field.kind === "bool") {
    if (/^(是|接受|允许|支持|yes|true)$/i.test(value)) return true;
    if (/^(否|不接受|不允许|不支持|no|false)$/i.test(value)) return false;
    return undefined;
  }
  if (field.kind === "url") {
    const url = /^\[[^\]]*\]\((https?:\/\/[^\s)]+)\)$/.exec(value)?.[1] ?? value;
    return safeLink(url) ? url : undefined;
  }
  return value;
}

export function recognizeRequirement(source: string): RecognizedRequirement {
  const fields: Record<string, RecognitionValue> = {};
  const warnings = new Set<string>();
  let customerName = "";
  const text = source.replace(/\\\r?\n/g, "\n").replace(/\\~/g, "~");
  // Match known labels without splitting punctuation or newlines within narrative values.
  const pattern = new RegExp(`(?:^|[\\s;；,，])(?:[-*•🎯\\d、.）)]+\\s*)?(${labels})\\s*[:：]`, "giu");
  const matches = Array.from(text.matchAll(pattern));
  const profile: string[] = [];
  const assign = (key: string, value: RecognitionValue) => {
    if (key in fields && fields[key] !== value) {
      warnings.add(`${definitions.find((field) => field.name === key)?.label ?? "需求 ID"}出现不同值，已保留首个值，请核对。`);
    } else fields[key] = value;
  };
  for (let index = 0; index < matches.length; index++) {
    const match = matches[index];
    const label = match[1];
    const key = aliasLookup[label.toLowerCase()];
    const raw = text.slice(match.index! + match[0].length, matches[index + 1]?.index ?? text.length)
      .trim().replace(/[;；,，]+$/, "").trim();
    if (!raw) continue;
    if (key === "customerName") { if (!customerName) customerName = raw; continue; }
    if (key === "project_id") { warnings.add("原文包含项目 ID，未自动用作需求 ID；如需沿用请手动填写。"); continue; }
    if (key === "arrival_date") { warnings.add(`人员到位时间“${raw}”未填入资源开始日期，请与资源使用周期核对。`); continue; }
    if (key === "unmapped") continue;
    if (key === "resource_period") {
      const parts = raw.split(/\s*(?:~|～|至|到|—|–)\s*/);
      const start = parts.length === 2 ? dateValue(parts[0]) : undefined;
      const end = parts.length === 2 ? dateValue(parts[1]) : undefined;
      if (start && end && start <= end) { assign("resource_start_date", start); assign("resource_end_date", end); }
      else warnings.add("资源使用周期无法确定完整起止日期，请手动填写。");
      continue;
    }
    if (key === "profile_part") { profile.push(`${label}：${raw}`); continue; }
    if (key === "claim_deadline") {
      const date = dateValue(raw);
      const deadline = deadlineValue(raw);
      if (date) assign("claim_deadline", date);
      if (deadline) assign("expires_at", deadline);
      else warnings.add("截止时间缺少完整日期或有效小时，请手动补充；未启用自动下架。");
      continue;
    }
    const value = typedValue(key, raw);
    if (value !== undefined) assign(key, value);
    else warnings.add(`${label}未能可靠识别，请手动核对。`);
  }
  if (profile.length) {
    const combined = [fields.personnel_profile, ...profile].filter(Boolean).join("\n");
    if (combined.length <= 4000) fields.personnel_profile = combined;
    else warnings.add("人员要求超过字段长度，完整内容保留在原文中，请人工整理。");
  }
  if (!fields.name) {
    const title = /^\s*【?([^\n:：]+?)】/.exec(text)?.[1]?.trim();
    if (title && title.length <= 200) { fields.name = title; warnings.add("需求名称从原文标题提取，请核对。"); }
  }
  return { customerName, fields, ...(warnings.size ? { warnings: [...warnings] } : {}) };
}
