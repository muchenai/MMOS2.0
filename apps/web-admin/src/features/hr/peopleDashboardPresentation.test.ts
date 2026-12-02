import { expect, it } from "vitest";
import {
  attributedName, detailEventLabel, foldStructure, granularityFor, issueObjectText, otherColor, percent, seriesColors,
  presetRange, sourceLabel, unverifiedColor,
} from "./peopleDashboardPresentation";

it.each([
  ["today", undefined, "day"],
  ["month", undefined, "day"],
  ["year", undefined, "week"],
  ["all", undefined, "month"],
  ["custom", ["2026-11-01", "2026-11-30"], "day"],
  ["custom", ["2026-06-01", "2026-11-26"], "week"],
  ["custom", ["2025-01-01", "2026-11-26"], "month"],
] as const)("uses %s %j as %s points", (preset, range, expected) => {
  expect(granularityFor(preset, range as [string, string] | undefined)).toBe(expected);
});

it.each([
  ["today", "2026-11-25", "2026-11-25"], ["week", "2026-11-25", "2026-11-23"],
  ["week", "2026-01-01", "2025-12-29"], ["month", "2026-11-25", "2026-11-01"],
  ["year", "2026-11-25", "2026-01-01"], ["all", "2026-11-25", undefined],
] as const)("预览 %s 截至 %s 的日期", (preset, until, start) => {
  expect(presetRange(preset, until)).toEqual(start ? [start, until] : undefined);
});

it("keeps the top five attributable groups and folds the rest and unverified records apart", () => {
  const groups = [
    ...["甲", "乙", "丙", "丁", "戊", "己", "庚"].map((label, index) => ({ key: label, label, people_count: 70 - index * 10, ratio: (70 - index * 10) / 300, state: "VALID" as const })),
    { key: "u", label: "未填写", people_count: 20, ratio: 20 / 300, state: "UNFILLED" as const },
  ];
  const { slices, valid, bars, total } = foldStructure(groups);
  expect(slices.map(slice => slice.label)).toEqual(["甲", "乙", "丙", "丁", "戊", "其余 2 项", "待核实/未填写"]);
  expect(slices.slice(0, 5).map(slice => slice.color)).toEqual([...seriesColors]);
  expect(slices[5]).toMatchObject({ people_count: 30, color: otherColor });
  expect(slices[6]).toMatchObject({ people_count: 20, color: unverifiedColor, note: "未填写" });
  expect(valid).toHaveLength(7);
  // Every group reaches the bar chart, verified ones first.
  expect(bars.map(group => group.label)).toEqual(["甲", "乙", "丙", "丁", "戊", "己", "庚", "未填写"]);
  expect(total).toBe(300);
});

it("names department and position cells by where the value came from", () => {
  expect(attributedName("研发", 1, "ASSIGNMENT")).toBe("研发");
  expect(attributedName("研发", 1, "PERSON_CURRENT")).toBe("研发");
  expect(attributedName(null, null, "ASSIGNMENT")).toBe("未填写");
  expect(attributedName(null, 4, "ASSIGNMENT")).toBe("历史待核实");
  expect(attributedName(null, null, "MISSING")).toBe("历史待核实");
});

it("names the record behind a notice without inventing a person", () => {
  expect(issueObjectText({ person_id: 3, employee_no: "E3", name: "王五", source_type: "PERSON", source_id: 3, detail: null })).toBe("E3 王五");
  expect(issueObjectText({ person_id: null, employee_no: null, name: null, source_type: "RESIGNATION", source_id: 9, detail: "离职记录：未关联" }))
    .toBe("离职办理 #9：离职记录：未关联");
  expect(issueObjectText({ person_id: null, employee_no: null, name: null, source_type: null, source_id: null, detail: "缺少来源" }))
    .toBe("未关联人员：缺少来源");
});

it("translates raw enums instead of leaking codes", () => {
  expect(detailEventLabel("HIRE")).toBe("入职");
  expect(sourceLabel("PERSON_HIRE_DATE")).toBe("入职日期");
  expect(sourceLabel("RESIGNATION_SCHEDULED")).toBe("已批离职（待生效）");
  expect(sourceLabel("SOMETHING_NEW")).toBe("其他来源");
  expect(percent(0.9372)).toBe("93.7%");
  expect(percent(0.0004)).toBe("0.04%");
});
