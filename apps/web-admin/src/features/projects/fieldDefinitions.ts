import { enumLabel } from "../../shared/presentation/enumPresentation";
import type { Schema } from "./api";

export const pricingMethods: Schema["PricingMethod"][] = ["包时", "包天", "包月", "计件"];
export const securityOptions = ["L1", "L2", "L3", "L4"].map((value) => ({ value, label: value }));

export type Field = {
  name: string;
  label: string;
  required?: boolean;
  max?: number;
  kind?: "text" | "long" | "url" | "date" | "datetime" | "number" | "bool" | "status" | "select";
  options?: { value: string; label: string }[];
};
export const projectStatusLabel = (value: string) => enumLabel("project", value);
export const masterDataStatusLabel = (value: string) => enumLabel("person", value);
export const progressFields: Field[] = [
  { name: "remarks", label: "备注", max: 4000, kind: "long" },
  {
    name: "management_document_url",
    label: "管理文档",
    max: 2000,
    kind: "url",
  },
  { name: "key_progress", label: "关键进展", max: 4000, kind: "long" },
];
export const projectFields: Field[] = [
  { name: "project_name", label: "项目名称", required: true, max: 200 },
  { name: "purpose", label: "用途", required: true, max: 1000 },
  { name: "business_type", label: "业务类型", required: true, max: 100 },
  {
    name: "confidentiality_level",
    label: "密级标记",
    kind: "select",
    options: securityOptions,
  },
  { name: "started_on", label: "开始日期", kind: "date" },
  { name: "ended_on", label: "结束日期", kind: "date" },
];
export const requirementGroups: { title: string; fields: Field[] }[] = [
  {
    title: "基础信息",
    fields: [
      { name: "name", label: "需求名称", required: true, max: 200 },
      { name: "business_type", label: "业务类型", required: true, max: 100 },
      {
        name: "pricing_method",
        label: "计价方式",
        required: true,
        kind: "select",
        options: pricingMethods.map((value) => ({ value, label: value })),
      },
      {
        name: "confidentiality_level",
        label: "密级标记",
        kind: "select",
        options: securityOptions,
      },
      { name: "business_tags", label: "业务标签", max: 1000 },
      { name: "domain_knowledge", label: "领域知识", max: 2000, kind: "long" },
      { name: "languages", label: "语言要求", max: 500 },
      { name: "tool_capabilities", label: "工具能力", max: 2000, kind: "long" },
      { name: "expires_at", label: "需求截止时间", kind: "datetime" },
    ],
  },
  {
    title: "人员需求",
    fields: [
      { name: "personnel_profile", label: "人员画像", max: 4000, kind: "long" },
      { name: "headcount", label: "需求人数", kind: "number" },
      { name: "personnel_level", label: "人员级别", max: 200 },
      { name: "expected_city", label: "期望城市", max: 200 },
      { name: "resource_start_date", label: "资源开始日期", kind: "date" },
      { name: "resource_end_date", label: "资源结束日期", kind: "date" },
      { name: "accepts_part_time", label: "接受兼职", kind: "bool" },
      { name: "daily_hours", label: "每日工时要求", max: 1000 },
    ],
  },
  {
    title: "文档与目标",
    fields: [
      { name: "rule_document_url", label: "规则文档", max: 2000, kind: "url" },
      { name: "target_efficiency", label: "效率目标", max: 2000, kind: "long" },
      { name: "target_accuracy", label: "准确率目标", max: 2000, kind: "long" },
    ],
  },
];
export function safeLink(value: string) {
  try {
    return ["http:", "https:"].includes(new URL(value).protocol);
  } catch {
    return false;
  }
}
export function display(value: unknown): string | number {
  if (value == null || value === "") return "—";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (typeof value === "object") return "—";
  return String(value);
}

export function pickFields(
  fields: Field[],
  values: Record<string, unknown>,
): Record<string, unknown> {
  return Object.fromEntries(
    fields.map((field) => [
      field.name,
      values[field.name] ??
        (["date", "datetime", "number", "bool"].includes(field.kind ?? "") ? null : ""),
    ]),
  );
}
