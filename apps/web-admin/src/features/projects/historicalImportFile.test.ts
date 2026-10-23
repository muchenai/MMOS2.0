import { expect, it } from "vitest";
import { parseHistoricalImportFile, readHistoricalImportFile } from "./historicalImportFile";

const row = { row_key: "synthetic-1", project_code: "SYN-001", project_name: "合成项目", pm_id: null, source_url: "https://example.com/source", source_label: "合成清单", hold_reason: "", selected: true };
it("keeps all 139 candidates and 15 held rows without guessing a manager", () => {
  const candidates = Array.from({ length: 154 }, (_, index) => ({ ...row, row_key: `row-${index}`, project_code: `SYN-${index}`, hold_reason: index >= 139 ? "需人工核对" : "", selected: index < 139 }));
  const parsed = parseHistoricalImportFile(JSON.stringify({ rows: candidates }));
  expect(parsed).toHaveLength(154);
  expect(parsed.filter(item => item.selected)).toHaveLength(139);
  expect(parsed.filter(item => item.hold_reason)).toHaveLength(15);
  expect(parsed[153]).toMatchObject({ hold_reason: "需人工核对", pm_id: null });
});
it.each([
  ["not json", "JSON"],
  ["{}", "数组"],
  [JSON.stringify({ rows: [{ ...row, salary: 100 }] }), "不支持的字段"],
  [JSON.stringify({ rows: [{ ...row, pm_id: "同名经理" }] }), "pm_id"],
  [JSON.stringify({ rows: [{ ...row, project_code: "x".repeat(65) }] }), "project_code"],
  [JSON.stringify({ rows: [{ ...row, row_key: "x".repeat(81) }] }), "row_key"],
  [JSON.stringify({ rows: [{ ...row, selected: 1 }] }), "selected"],
  [JSON.stringify({ rows: [row, row] }), "row_key"],
  [JSON.stringify({ rows: Array.from({ length: 501 }, (_, index) => ({ ...row, row_key: `${index}` })) }), "500"],
])("rejects unsafe input case %# with actionable feedback", (input, message) => {
  expect(() => parseHistoricalImportFile(input)).toThrow(message);
});
it("bounds the file before reading it", async () => {
  const file = new File([new Uint8Array(1024 * 1024 + 1)], "too-large.json");
  await expect(readHistoricalImportFile(file)).rejects.toThrow("1 MiB");
});
