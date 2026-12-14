import dayjs from "dayjs";
import type { Schema } from "../projects/api";
import type { PeopleDashboardDetailsQuery, PeopleDashboardQuery } from "./peopleDashboardApi";

export type Granularity = NonNullable<PeopleDashboardQuery["granularity"]>;
export type EventType = NonNullable<PeopleDashboardDetailsQuery["event_type"]>;
type Group = Schema["PeopleDashboardGroup"];
type Detail = Schema["PeopleDashboardDetail"];
type IssueObject = Schema["PeopleDashboardIssueObject"];

/** Validated categorical order (brand blue first); text never wears these colors. */
export const seriesColors = ["#3563E9", "#F47230", "#00B894", "#F2A600", "#EE7FAC"] as const;
/** Neutral slices: folded remainder and records that cannot be attributed yet. */
export const otherColor = "#8299B3";
export const unverifiedColor = "#C3CCD8";
export const hireColor = seriesColors[0];
export const leaveColor = seriesColors[1];

export const eventLabels: Record<EventType, string> = { active: "在职", hire: "入职", leave: "离职" };
const detailEventLabels: Record<string, string> = { ACTIVE: "在职", HIRE: "入职", LEAVE: "离职" };
const sourceLabels: Record<string, string> = {
  ASSIGNMENT: "任职记录",
  FEISHU_PERSONNEL_SOURCE: "飞书人员主库",
  PERSON: "人员档案",
  PERSON_CURRENT: "人员档案",
  PERSON_HIRE_DATE: "入职日期",
  RESIGNATION: "离职办理",
  RESIGNATION_SCHEDULED: "已批离职（待生效）",
};
const stateLabels: Record<Group["state"], string> = { VALID: "有效", UNFILLED: "未填写", HISTORY_UNVERIFIED: "历史待核实" };

export const detailEventLabel = (value: string) => detailEventLabels[value] ?? "未知类型";
export const sourceLabel = (value: string) => sourceLabels[value] ?? "其他来源";
export const stateLabel = (value: Group["state"]) => stateLabels[value] ?? "待核实";
export const percent = (ratio: number) => `${(ratio * 100).toFixed(ratio > 0 && ratio < 0.001 ? 2 : 1)}%`;

/**
 * A department or position cell: a day with no traceable assignment is history to
 * verify, an empty field on a real record is unfilled, and a missing name for a
 * known id is history whose name was never captured.
 */
export function attributedName(name: string | null, id: number | null, attribution: Detail["attribution"]) {
  if (attribution === "MISSING") return "历史待核实";
  if (name) return name;
  return id == null ? "未填写" : "历史待核实";
}

/** One record behind a data notice, named only when the viewer may see the person. */
export function issueObjectText(item: IssueObject) {
  const who = item.person_id != null
    ? [item.employee_no, item.name].filter(Boolean).join(" ") || `人员 #${item.person_id}`
    : item.source_id != null ? `${sourceLabel(item.source_type ?? "")} #${item.source_id}` : "未关联人员";
  return item.detail ? `${who}：${item.detail}` : who;
}

export function presetRange(preset: PeopleDashboardQuery["preset"], until: string): [string, string] | undefined {
  const end = dayjs(until);
  switch (preset) {
    case "today": return [until, until];
    case "week": return [end.subtract((end.day() + 6) % 7, "day").format("YYYY-MM-DD"), until];
    case "month": return [end.startOf("month").format("YYYY-MM-DD"), until];
    case "year": return [end.startOf("year").format("YYYY-MM-DD"), until];
    default: return undefined;
  }
}

/** Daily points for a month or less, weekly up to about half a year, monthly beyond. */
export function granularityFor(preset: PeopleDashboardQuery["preset"], range?: [string, string]): Granularity {
  if (preset === "today" || preset === "week" || preset === "month") return "day";
  if (preset === "year") return "week";
  if (preset === "all" || !range) return "month";
  const days = dayjs(range[1]).diff(dayjs(range[0]), "day") + 1;
  return days <= 31 ? "day" : days <= 183 ? "week" : "month";
}

export const scopeText = (from: string, to: string) => from === to ? from : `${from} 至 ${to}`;

export function periodLabel(start: string, granularity: Granularity) {
  return granularity === "month" ? dayjs(start).format("YYYY-MM") : dayjs(start).format("MM-DD");
}

const groupLabel = (group: Group) => group.state === "VALID" || group.label === stateLabel(group.state)
  ? group.label : `${group.label}（${stateLabel(group.state)}）`;

const employmentColors: Record<string, string> = {
  FULL_TIME: seriesColors[0], INTERN: seriesColors[1], STUDENT_INTERN: seriesColors[2],
  FORMER_INTERN: seriesColors[3], PART_TIME_LABOR: seriesColors[4],
};

/** 员工类型逐项显示；颜色只区分档案分类，不代表来源已核实。 */
export function employmentStructure(groups: readonly Group[]) {
  const prefix = "employment_type:type:";
  const bars = [...groups].sort((a, b) => b.people_count - a.people_count).map(group => {
    const known = group.key.startsWith(prefix);
    return { ...group, label: known ? group.label : groupLabel(group),
      color: known ? employmentColors[group.key.slice(prefix.length)] ?? otherColor : unverifiedColor };
  });
  const slices: StructureSlice[] = bars;
  return { bars, slices, pending: bars.filter(group => !group.key.startsWith(prefix)),
    total: bars.reduce((sum, group) => sum + group.people_count, 0) };
}

export type StructureSlice = { key: string; label: string; people_count: number; ratio: number; color: string; note?: string };

/**
 * The top five attributable groups keep their own color; the rest fold into one
 * neutral "其余" slice, and unfilled / unverified records stay in a separate neutral
 * slice so they are never read as a real category.
 */
export function foldStructure(groups: readonly Group[], top = 5) {
  const valid = groups.filter(group => group.state === "VALID").sort((a, b) => b.people_count - a.people_count);
  const pending = groups.filter(group => group.state !== "VALID").sort((a, b) => b.people_count - a.people_count);
  const slices: StructureSlice[] = valid.slice(0, top).map((group, index) => ({ ...group, color: seriesColors[index] }));
  const rest = valid.slice(top);
  if (rest.length) slices.push({
    key: "other", label: `其余 ${rest.length} 项`, color: otherColor,
    people_count: rest.reduce((sum, group) => sum + group.people_count, 0),
    ratio: rest.reduce((sum, group) => sum + group.ratio, 0),
  });
  if (pending.length) slices.push({
    key: "pending", label: "待核实/未填写", color: unverifiedColor,
    people_count: pending.reduce((sum, group) => sum + group.people_count, 0),
    ratio: pending.reduce((sum, group) => sum + group.ratio, 0),
    note: pending.map(groupLabel).join("、"),
  });
  // The bar chart lists every group: verified ones first, then the pending ones in gray.
  const bars = [...valid, ...pending].map(group => ({ ...group, label: groupLabel(group),
    color: group.state === "VALID" ? hireColor : unverifiedColor }));
  return { slices, valid, pending, bars, total: groups.reduce((sum, group) => sum + group.people_count, 0) };
}
