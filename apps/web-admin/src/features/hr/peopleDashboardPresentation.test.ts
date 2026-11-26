import { expect, it } from "vitest";
import { detailEventLabel, foldStructure, granularityFor, otherColor, percent, seriesColors, sourceLabel, unverifiedColor } from "./peopleDashboardPresentation";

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

it("keeps the top five attributable groups and folds the rest and unverified records apart", () => {
  const groups = [
    ...["甲", "乙", "丙", "丁", "戊", "己", "庚"].map((label, index) => ({ key: label, label, people_count: 70 - index * 10, ratio: (70 - index * 10) / 300, state: "VALID" as const })),
    { key: "u", label: "未填写", people_count: 20, ratio: 20 / 300, state: "UNFILLED" as const },
  ];
  const { slices, valid, total } = foldStructure(groups);
  expect(slices.map(slice => slice.label)).toEqual(["甲", "乙", "丙", "丁", "戊", "其余 2 项", "待核实/未填写"]);
  expect(slices.slice(0, 5).map(slice => slice.color)).toEqual([...seriesColors]);
  expect(slices[5]).toMatchObject({ people_count: 30, color: otherColor });
  expect(slices[6]).toMatchObject({ people_count: 20, color: unverifiedColor, note: "未填写（未填写）" });
  expect(valid).toHaveLength(7);
  expect(total).toBe(300);
});

it("translates raw enums instead of leaking codes", () => {
  expect(detailEventLabel("HIRE")).toBe("入职");
  expect(sourceLabel("PERSON_HIRE_DATE")).toBe("入职日期");
  expect(sourceLabel("SOMETHING_NEW")).toBe("其他来源");
  expect(percent(0.9372)).toBe("93.7%");
  expect(percent(0.0004)).toBe("0.04%");
});
