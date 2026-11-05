import type { Schema } from "../projects/api";

export const diagnosticCategories: Record<string, string> = {
  date: "日期问题", number: "数值问题", identity: "人员识别", project: "项目归属",
  structure: "表格结构", text: "文本问题", other: "其他问题",
};

export function diagnosticLocation(row: Schema["OutputErrorOut"]) {
  if (row.location_kind === "SHEET_ROW" && row.source_row != null) return `第 ${row.source_row} 行`;
  if (row.location_kind === "BASE_RECORD" && row.source_record_id) return `记录 ${row.source_record_id}`;
  return "位置未记录";
}

