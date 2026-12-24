import { enumLabel } from "../../shared/presentation/enumPresentation";
import type { Schema } from "./api";

export const pricingMethods: Schema["PricingMethod"][] = ["包时", "包天", "包月", "计件"];
export const securityOptions = ["L1", "L2", "L3", "L4"].map((value) => ({ value, label: value }));

export type Field = {
  name: string;
  label: string;
  required?: boolean;
  max?: number;
  placeholder?: string;
  kind?: "text" | "long" | "url" | "date" | "datetime" | "number" | "bool" | "status" | "select";
  options?: { value: string; label: string }[];
};
export const projectStatusLabel = (value: string) => enumLabel("project", value);
export const masterDataStatusLabel = (value: string) => enumLabel("person", value);
export const progressFields: Field[] = [
  { name: "remarks", label: "备注", max: 4000, kind: "long", placeholder: "请输入项目备注信息" },
  {
    name: "management_document_url",
    label: "管理文档",
    max: 2000,
    kind: "url",
    placeholder: "请输入 http(s) 管理文档链接",
  },
  { name: "key_progress", label: "关键进展", max: 4000, kind: "long", placeholder: "请输入项目当前关键进展" },
];
export const projectFields: Field[] = [
  { name: "project_name", label: "项目名称", required: true, max: 200, placeholder: "请输入项目名称" },
  { name: "purpose", label: "用途", required: true, max: 1000, placeholder: "简述项目用途与业务目标" },
  { name: "business_type", label: "业务类型", required: true, max: 100, placeholder: "例如：文本标注、语音质检、视频评测" },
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
      { name: "name", label: "需求名称", required: true, max: 200, placeholder: "请输入需求名称，如语音转写标注需求" },
      { name: "business_type", label: "业务类型", required: true, max: 100, placeholder: "例如：文本标注、语音质检、图像分割、大模型评测" },
      {
        name: "pricing_method",
        label: "计价方式",
        kind: "select",
        options: pricingMethods.map((value) => ({ value, label: value })),
      },
      {
        name: "confidentiality_level",
        label: "密级标记",
        kind: "select",
        options: securityOptions,
      },
      { name: "business_tags", label: "业务标签", max: 1000, placeholder: "例如：多模态、金融领域、加急交付，多个标签用顿号分隔" },
      { name: "domain_knowledge", label: "领域知识", max: 2000, kind: "long", placeholder: "例如：具备医疗、法律或金融背景，熟悉相关术语规范" },
      { name: "languages", label: "语言要求", max: 500, placeholder: "例如：中文母语、英语 CET-6 及以上、日语 N2" },
      { name: "tool_capabilities", label: "工具能力", max: 2000, kind: "long", placeholder: "例如：熟练使用 LabelStudio、CVAT、Excel 等标注与质检工具" },
      { name: "expires_at", label: "需求截止时间", kind: "datetime" },
    ],
  },
  {
    title: "人员需求",
    fields: [
      { name: "personnel_profile", label: "人员画像", max: 4000, kind: "long", placeholder: "简述所需人员的学历、行业经验与稳定性要求" },
      { name: "headcount", label: "需求人数", kind: "number", placeholder: "请输入正整数，如 20" },
      { name: "personnel_level", label: "人员级别", max: 200, placeholder: "例如：初级标注员、资深质检、项目组长（无要求可填无）" },
      { name: "expected_city", label: "期望城市", max: 200, placeholder: "例如：重庆、成都、线上远程，多个城市用顿号分隔" },
      { name: "resource_start_date", label: "资源开始日期", kind: "date" },
      { name: "resource_end_date", label: "资源结束日期", kind: "date" },
      { name: "accepts_part_time", label: "接受兼职", kind: "bool" },
      { name: "daily_hours", label: "每日工时要求", max: 1000, placeholder: "例如：8 小时/天，每周不少于 5 天" },
    ],
  },
  {
    title: "文档与目标",
    fields: [
      { name: "rule_document_url", label: "规则文档", max: 2000, kind: "url", placeholder: "请输入 http(s) 规则文档链接，如飞书文档地址" },
      { name: "target_efficiency", label: "效率目标", max: 2000, kind: "long", placeholder: "例如：人均 300 题/天 或 50 分钟音频/天" },
      { name: "target_accuracy", label: "准确率目标", max: 2000, kind: "long", placeholder: "例如：初标 ≥ 95%，质检抽检 ≥ 98%" },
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
