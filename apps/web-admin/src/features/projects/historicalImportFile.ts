import type { Schema } from "./api";

const maxBytes = 1024 * 1024;
const lengths = { row_key: 80, project_code: 64, project_name: 200, source_url: 2000, source_label: 200, hold_reason: 1000 };
const fields = [...Object.keys(lengths), "pm_id", "selected"];

export function parseHistoricalImportFile(text: string): Schema["HistoricalProjectImportRow"][] {
  if (new TextEncoder().encode(text).length > maxBytes) throw new Error("候选文件不得超过 1 MiB。");
  let input: unknown;
  try { input = JSON.parse(text); } catch { throw new Error("无法解析 JSON，请使用样例格式。"); }
  if (!input || typeof input !== "object" || Array.isArray(input) || !("rows" in input) || !Array.isArray(input.rows)) throw new Error("候选 JSON 须为包含 rows 数组的对象。");
  if (Object.keys(input).some(key => key !== "rows")) throw new Error("候选 JSON 包含不支持的字段，仅允许 rows。");
  if (!input.rows.length || input.rows.length > 500) throw new Error("候选数量须为 1 至 500 条。");
  const keys = new Set<string>();
  return input.rows.map((value: unknown, index: number) => {
    const fail = (message: string): never => { throw new Error(`第 ${index + 1} 行：${message}`); };
    if (!value || typeof value !== "object" || Array.isArray(value)) return fail("须为项目对象。");
    const item: Record<string, unknown> = Object.fromEntries(Object.entries(value));
    if (Object.keys(item).some(key => !fields.includes(key))) return fail("包含不支持的字段，仅允许项目候选信息。");
    const stringField = (key: keyof typeof lengths): string => {
      const content = item[key];
      if (typeof content !== "string" || content.length > lengths[key]) return fail(`${key} 须为不超过 ${lengths[key]} 字符的文本。`);
      return content;
    };
    const row_key = stringField("row_key");
    if (!row_key.trim() || keys.has(row_key)) return fail("row_key 须非空且唯一。");
    keys.add(row_key);
    const pm_id = item.pm_id;
    if (pm_id !== null && (typeof pm_id !== "number" || !Number.isSafeInteger(pm_id) || pm_id <= 0)) return fail("pm_id 须为有效人员 ID 或 null，请在预览页明确选择 PM。");
    if (typeof item.selected !== "boolean") return fail("selected 须为 true 或 false。");
    return { row_key, project_code: stringField("project_code"), project_name: stringField("project_name"), source_url: stringField("source_url"), source_label: stringField("source_label"), hold_reason: stringField("hold_reason"), pm_id, selected: item.selected };
  });
}

export async function readHistoricalImportFile(file: File): Promise<Schema["HistoricalProjectImportRow"][]> {
  if (file.size > maxBytes) throw new Error("候选文件不得超过 1 MiB。");
  if (!file.name.toLowerCase().endsWith(".json")) throw new Error("请选择 JSON 候选文件。");
  return parseHistoricalImportFile(await file.text());
}

export const historicalImportExample = JSON.stringify({ rows: [{ row_key: "source-row-1", project_code: "HISTORY-001", project_name: "合成历史项目", pm_id: null, source_url: "https://example.com/source", source_label: "历史项目清单", hold_reason: "", selected: true }] }, null, 2);
