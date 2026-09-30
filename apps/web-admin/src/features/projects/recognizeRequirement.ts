import { requirementGroups } from "./fieldDefinitions";

type RecognitionValue = string | number | boolean;

export type RecognizedRequirement = {
  customerName: string;
  fields: Record<string, RecognitionValue>;
};

const aliases: Record<string, string> = {
  需求ID: "requirement_code",
  需求id: "requirement_code",
  "需求 ID": "requirement_code",
  需求编号: "requirement_code",
  "Requirement ID": "requirement_code",
  项目名称: "name",
  项目名: "name",
  需求名称: "name",
  客户: "customerName",
  客户名称: "customerName",
  甲方: "customerName",
  任务类型: "business_type",
  计价: "pricing_method",
  密级: "confidentiality_level",
  规则文档链接: "rule_document_url",
  文档链接: "rule_document_url",
};

for (const group of requirementGroups) {
  for (const field of group.fields) aliases[field.label] = field.name;
}
const inlineLabel = Object.keys(aliases)
  .sort((left, right) => right.length - left.length)
  .map((label) => label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
  .join("|");
const inlineSeparator = new RegExp(`[,，](?=\\s*(?:${inlineLabel})\\s*[:：])`);

function dateValue(value: string): string | undefined {
  const match = /^(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?$/.exec(value);
  if (!match) return undefined;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const date = new Date(Date.UTC(year, month - 1, day));
  if (
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() + 1 !== month ||
    date.getUTCDate() !== day
  ) return undefined;
  return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function typedValue(key: string, raw: string): RecognitionValue | undefined {
  const value = raw.trim();
  if (!value) return undefined;
  if (key === "requirement_code") {
    return value.length <= 64 && /^[A-Za-z0-9][A-Za-z0-9-]*$/.test(value)
      ? value
      : undefined;
  }
  const field = requirementGroups.flatMap((group) => group.fields).find((item) => item.name === key);
  if (!field) return undefined;
  if (field.max && value.length > field.max) return undefined;
  if (field.kind === "select") {
    return field.options?.some((option) => option.value === value) ? value : undefined;
  }
  if (field.kind === "date") return dateValue(value);
  if (field.kind === "number") {
    const match = /^(\d+)\s*人?$/.exec(value);
    const number = match ? Number(match[1]) : NaN;
    return Number.isSafeInteger(number) && number > 0 && number <= 2147483647
      ? number
      : undefined;
  }
  if (field.kind === "bool") {
    if (/^(是|接受|允许|支持|yes|true)$/i.test(value)) return true;
    if (/^(否|不接受|不允许|不支持|no|false)$/i.test(value)) return false;
    return undefined;
  }
  if (field.kind === "url") {
    try {
      if (!["http:", "https:"].includes(new URL(value).protocol)) return undefined;
    } catch {
      return undefined;
    }
  }
  return value;
}

export function recognizeRequirement(source: string): RecognizedRequirement {
  const fields: Record<string, RecognitionValue> = {};
  let customerName = "";
  for (const segment of source.split(/[\r\n；;]+/).flatMap((line) => line.split(inlineSeparator))) {
    const match = /^\s*(?:[-*•]\s*)?([^:：]+?)\s*[:：]\s*(.*?)\s*$/.exec(segment);
    if (!match) continue;
    const key = aliases[match[1].trim().normalize("NFKC")];
    if (!key) continue;
    if (key === "customerName") {
      if (!customerName) customerName = match[2].trim();
      continue;
    }
    if (key in fields) continue;
    const value = typedValue(key, match[2]);
    if (value !== undefined) fields[key] = value;
  }
  return { customerName, fields };
}
