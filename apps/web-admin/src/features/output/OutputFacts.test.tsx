import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import type { OutputFact } from "./api";
import { OutputFacts } from "./OutputFacts";

const preferenceKey = "mmos.output.columns.v1";
const row: OutputFact = {
  effective_quantity_basis: "",
  id: 1,
  project_id: 12,
  person_key: "external:12:张三",
  can_view_person: true,
  person_view_reason: "",
  employee_no: "",
  person_name: "张三",
  person_type: "外部",
  work_date: "2026-10-13",
  work_type: "标注",
  subproject_identifier: "",
  record_kind: "DETAIL",
  parent_record_key: "",
  confirmation_status: "待确认",
  normalized_fields: {},
  missing_columns: [],
  source_record_key: "r1",
  logical_source_id: "current",
  updated_at: "2026-10-14T10:00:00+08:00",
};
const standardFields = [
  "工号", "日期", "姓名", "人员类型", "外部人员类型", "项目标识", "子项目标识",
  "项目名称", "子项目名称", "项目角色", "工作类型", "子任务名称", "备注", "特殊人员备注",
  "出勤工时", "项目结算工时", "目标产量", "产出量", "有效产出量", "被抽检量",
  "质检通过量", "返修量", "准确率", "是否审核", "优秀绩效", "试标成本", "确认状态",
];
const defaultHeaders = [
  "日期", "姓名", "工号", "人员类型", "项目标识", "项目名称", "项目角色", "工作类型",
  "子任务名称", "备注", "出勤工时", "项目结算工时", "产出量", "有效产出量",
  "确认状态", "待确认量", "是否在项", "来源", "更新时间", "操作",
];
function showFacts(normalizedFields: OutputFact["normalized_fields"] = {}) {
  return render(
    <AppProviders>
      <OutputFacts rows={[{ ...row, normalized_fields: normalizedFields }]} count={1} page={1} onPage={vi.fn()} currentSource="current" />
    </AppProviders>,
  );
}
function headers() {
  return screen.getAllByRole("columnheader").map((header) => header.textContent);
}
async function openColumns() {
  fireEvent.click(screen.getByRole("button", { name: "列配置" }));
  await screen.findByLabelText("显示列：出勤工时");
}
beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

it.each(["", "E001"])("keeps an unresolvable person as text even with employee number %s", async (employeeNo) => {
  const onPerson = vi.fn();
  render(<AppProviders><OutputFacts rows={[{ ...row, employee_no: employeeNo, can_view_person: false, person_view_reason: "无法定位人员" }]} count={1} page={1} onPage={vi.fn()} currentSource="current" onPerson={onPerson} /></AppProviders>);
  expect(screen.queryByRole("button", { name: "张三" })).not.toBeInTheDocument();
  fireEvent.mouseOver(screen.getByText("张三"));
  expect(await screen.findByRole("tooltip")).toHaveTextContent("无法定位人员");
  fireEvent.click(screen.getByText("张三"));
  expect(onPerson).not.toHaveBeenCalled();
});

it("opens an allowed external identity without an employee number", () => {
  const onPerson = vi.fn();
  render(<AppProviders><OutputFacts rows={[row]} count={1} page={1} onPage={vi.fn()} currentSource="current" onPerson={onPerson} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "张三" }));
  expect(onPerson).toHaveBeenCalledWith(row.person_key, row.logical_source_id);
});

it("never offers person navigation for summary rows", () => {
  render(<AppProviders><OutputFacts rows={[{ ...row, record_kind: "SUMMARY", can_view_person: false, person_view_reason: "汇总行不可查看人员" }]} count={1} page={1} onPage={vi.fn()} currentSource="current" onPerson={vi.fn()} /></AppProviders>);
  expect(screen.getByText("项目汇总")).toBeVisible();
  expect(screen.queryByRole("button", { name: "张三" })).not.toBeInTheDocument();
});

it.each([
  { quantity: 0, category: "兼职", expectedQuantity: "0", expectedCategory: "兼职" },
  { quantity: "0", category: "供应商", expectedQuantity: "0", expectedCategory: "供应商" },
  { quantity: null, category: null, expectedQuantity: "—", expectedCategory: "—" },
  { quantity: undefined, category: undefined, expectedQuantity: "—", expectedCategory: "—" },
])("shows source values without inferring missing fields: $quantity / $category", async ({ quantity, category, expectedQuantity, expectedCategory }) => {
  localStorage.setItem(preferenceKey, JSON.stringify(["质检通过量", "外部人员类型"]));
  showFacts({ 质检通过量: quantity, 外部人员类型: category, 有效产出量: "99" });
  const cells = screen.getAllByRole("row").find((item) => item.textContent?.includes("张三"))!;
  expect(within(cells).getAllByRole("cell").slice(3, 5).map((cell) => cell.textContent)).toEqual([expectedCategory, expectedQuantity]);
  fireEvent.click(screen.getByRole("button", { name: "全部字段" }));
  const dialog = await screen.findByRole("dialog");
  expect(new Set(within(dialog).getAllByRole("columnheader").map((label) => label.textContent))).toEqual(new Set(standardFields));
  for (const [label, expected] of [["质检通过量", expectedQuantity], ["外部人员类型", expectedCategory]]) {
    const fieldRow = within(dialog).getByText(label).closest("tr")!;
    expect(within(fieldRow).getByRole("cell").textContent).toBe(expected);
  }
});

it("preserves old preferences, filters unknown keys and persists newly selected source fields", async () => {
  localStorage.setItem(preferenceKey, JSON.stringify(["备注", "旧字段", "日期", 42]));
  const longCategory = "源表外部人员类型长文本".repeat(20);
  let view = showFacts({ 质检通过量: 0, 外部人员类型: longCategory });
  expect(headers()).toEqual(["日期", "姓名", "工号", "备注", "操作"]);
  await openColumns();
  for (const label of ["质检通过量", "外部人员类型"]) {
    expect(screen.getByLabelText(`显示列：${label}`)).not.toBeChecked();
    fireEvent.click(screen.getByLabelText(`显示列：${label}`));
  }
  expect(screen.getByRole("cell", { name: "0" })).toBeVisible();
  expect(screen.getByRole("cell", { name: longCategory })).toHaveTextContent(longCategory);
  view.unmount();
  view = showFacts({ 质检通过量: 0, 外部人员类型: longCategory });
  expect(headers()).toEqual(["日期", "姓名", "工号", "外部人员类型", "备注", "质检通过量", "操作"]);
  expect(JSON.parse(localStorage.getItem(preferenceKey)!)).toEqual(["备注", "质检通过量", "外部人员类型"]);
  fireEvent.click(screen.getByRole("button", { name: "全部字段" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(longCategory)).toHaveStyle({ overflowWrap: "anywhere" });
  view.unmount();
});

it("restores the unchanged default columns immediately and after remount", async () => {
  const initial = showFacts();
  expect(headers()).toEqual(defaultHeaders);
  initial.unmount();
  localStorage.setItem(preferenceKey, JSON.stringify(["质检通过量", "外部人员类型"]));
  const custom = showFacts();
  expect(screen.queryByRole("columnheader", { name: "出勤工时" })).not.toBeInTheDocument();
  await openColumns();
  fireEvent.click(screen.getByRole("button", { name: "恢复默认" }));
  expect(headers()).toEqual(defaultHeaders);
  expect(screen.getByLabelText("显示列：出勤工时")).toBeChecked();
  expect(screen.getByLabelText("显示列：质检通过量")).not.toBeChecked();
  expect(screen.getByLabelText("显示列：外部人员类型")).not.toBeChecked();
  custom.unmount();
  showFacts();
  expect(headers()).toEqual(defaultHeaders);
});

it("restores the page even when saving browser preferences fails", async () => {
  localStorage.setItem(preferenceKey, JSON.stringify(["质检通过量"]));
  showFacts();
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("Storage unavailable", "SecurityError"); });
  await openColumns();
  fireEvent.click(screen.getByRole("button", { name: "恢复默认" }));
  expect(headers()).toEqual(defaultHeaders);
  fireEvent.click(screen.getByLabelText("显示列：外部人员类型"));
  expect(screen.getByRole("columnheader", { name: "外部人员类型" })).toBeVisible();
});


it("shows business effective quantity separately from the original source value", async () => {
  const businessRow = { ...row, effective_quantity: "200", source_effective_quantity: "60", effective_quantity_basis: "AWAITING_ACCEPTANCE", normalized_fields: { 产出量: "200", 有效产出量: "60" } };
  render(<AppProviders><OutputFacts rows={[businessRow]} count={1} page={1} onPage={vi.fn()} currentSource="current" /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "全部字段" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveTextContent("原始有效产出量");
  expect(dialog).toHaveTextContent("200");
  expect(dialog).toHaveTextContent("60");
});

it("scopes column preferences by accountKey with fallback migration from legacy key", async () => {
  localStorage.setItem(preferenceKey, JSON.stringify(["质检通过量"]));
  const view = render(
    <AppProviders>
      <PilotNavigationProvider path="/outputs/projects/12" userId={7}>
        <OutputFacts rows={[row]} count={1} page={1} onPage={vi.fn()} currentSource="current" />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  // Migrates initial state from legacy key when account-scoped key is absent.
  expect(headers()).toEqual(["日期", "姓名", "工号", "质检通过量", "操作"]);
  await openColumns();
  fireEvent.click(screen.getByLabelText("显示列：备注"));
  expect(JSON.parse(localStorage.getItem(`${preferenceKey}.7`) || "[]")).toEqual(["质检通过量", "备注"]);
  // Legacy key was not overwritten by account 7's writes.
  expect(JSON.parse(localStorage.getItem(preferenceKey) || "[]")).toEqual(["质检通过量"]);
  view.unmount();
});
