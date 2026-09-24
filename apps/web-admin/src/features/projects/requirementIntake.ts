export const REQUIRED_FIELDS = ["项目名称", "业务类型", "客户"] as const;

export const FIELD_GROUPS = [
  ["项目需求标识", "项目名称", "业务类型", "客户", "计价方式", "密级", "业务标签"],
  ["垂类知识", "语言能力", "平台工具能力", "规则文档", "抢单截至时间"],
  ["标注人员画像", "需求人数", "人力等级", "期望城市", "资源使用周期"],
  ["目标人效果", "目标准确率", "是否接受兼职作业", "每日工作时长"],
] as const;

export const FIELD_KEYS = FIELD_GROUPS.flat();

const BUSINESS_TYPES = [
  "标注",
  "采集",
  "审核",
  "评测",
  "翻译",
  "ASR/TTS",
  "图像",
  "文本",
  "音频",
  "视频",
];
const CLIENTS = ["字节", "腾讯", "阿里", "京东", "海天瑞声"];
const PRICING = ["计件", "包天", "包时", "包月"];

export function blankFields(key: string): Record<string, string> {
  return Object.fromEntries(
    FIELD_KEYS.map((field) => [field, field === "项目需求标识" ? key : ""]),
  );
}

export function fieldFromText(text: string, fieldNames: string[]) {
  const names = fieldNames
    .map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .join("|");
  const match = text.match(
    new RegExp(
      `(?:^|[\\n；;，,])\\s*(?:${names})\\s*[:：]\\s*([^\\n；;，,]+)`,
      "i",
    ),
  );
  return match?.[1]?.trim() ?? "";
}

export type RecognizedRequirement = {
  key: string;
  fields: Record<string, string>;
  summary: string;
  doc: string;
};

export function recognizeRequirement(
  text: string,
  key = `REQ-${Date.now()}`,
): RecognizedRequirement {
  const source = text.trim();
  const fields = blankFields(key);
  fields["项目名称"] = fieldFromText(source, ["项目名称", "项目名"]);
  fields["业务类型"] =
    fieldFromText(source, ["业务类型", "任务类型"]) ||
    BUSINESS_TYPES.find((value) => source.includes(value)) ||
    "";
  fields["客户"] =
    fieldFromText(source, ["客户", "甲方"]) ||
    CLIENTS.find((value) => source.includes(value)) ||
    "";
  fields["计价方式"] =
    fieldFromText(source, ["计价方式", "计价"]) ||
    PRICING.find((value) => source.includes(value)) ||
    "";
  for (const field of FIELD_KEYS) {
    if (
      (REQUIRED_FIELDS as readonly string[]).includes(field) ||
      field === "项目需求标识"
    ) {
      continue;
    }
    const value = fieldFromText(source, [field]);
    if (value) fields[field] = value;
  }
  const doc = source.match(/https?:\/\/[^\s，；;]+/i)?.[0] ?? "";
  if (doc) fields["规则文档"] = fields["规则文档"] || doc;
  return { key, fields, summary: source, doc };
}

export function dateOrNull(value: string): string | null {
  const match = value.trim().match(/^(\d{4}-\d{2}-\d{2})/);
  return match?.[1] ?? null;
}

export function rangeOrNull(value: string) {
  const match = value.match(
    /(\d{4})[.-](\d{2})[.-](\d{2})\s*[~～至-]+\s*(\d{4})[.-](\d{2})[.-](\d{2})/,
  );
  if (!match) return { start: null, end: null };
  return {
    start: `${match[1]}-${match[2]}-${match[3]}`,
    end: `${match[4]}-${match[5]}-${match[6]}`,
  };
}
