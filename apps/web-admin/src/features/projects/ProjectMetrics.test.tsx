import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectMetrics } from "./ProjectMetrics";
import { projectMetricsFixture } from "../../test/projectMetricsFixture";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import type { Schema } from "./api";
const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PUT: put, PATCH: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const outputFact = (overrides: Partial<Schema["OutputFactOut"]> = {}): Schema["OutputFactOut"] => ({
  id: 1, project_id: 7, logical_source_id: "source-1", record_kind: "DETAIL",
  person_key: "person-1", person_name: "人员甲", employee_no: "E001", person_type: "INTERNAL",
  person_category: "internal", can_view_person: true, person_view_reason: "",
  work_date: "2026-10-01", work_type: "标注", confirmation_status: "已确认", quantity_unit: "条",
  effective_quantity: "3", effective_quantity_basis: "SOURCE", source_effective_quantity: "3",
  normalized_fields: { "产出量": "3", "出勤工时": "8", "项目结算工时": "7" },
  source_record_key: "record-1", parent_record_key: "", subproject_identifier: "",
  missing_columns: [], updated_at: "2026-10-01T18:00:00+08:00", ...overrides,
});

beforeEach(() => { get.mockReset(); put.mockReset(); put.mockResolvedValue(ok({})); get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? projectMetricsFixture : { count: 0, items: [] })); });
const mount = (view: "output" | "attendance" = "output", navigate = vi.fn()) => render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><ProjectMetrics view={view} projectId={7} navigate={navigate} onDocuments={vi.fn()} /></AppProviders></ConfigProvider>);
it("shows the effective output trend and offers numeric issue details", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? {
    ...projectMetricsFixture, output: { ...projectMetricsFixture.output, quantity_basis: "EFFECTIVE", data_issue_count: 1,
      data_issue_summary: [{ column: "有效产出量", reason: "MISSING_COLUMN", count: 1 }] },
  } : path.endsWith("/data-issues") ? { count: 1, items: [{ key: "fact:1:effective_quantity", work_date: "2026-10-01", employee_no: "E1", person_name: "人员甲", column: "有效产出量", reason: "MISSING_COLUMN", source_value: "", job_id: null }] } : { count: 0, items: [] }));
  mount();
  expect(await screen.findByText("每日有效产量")).toBeVisible();
  expect(screen.getByText("有效人效")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看数据异常" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText("人员甲")).toBeInTheDocument();
  expect(within(dialog).getByText("缺少对应列或字段映射")).toBeInTheDocument();
});
it("explains rejected rows in Chinese with their sync row error", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? {
    ...projectMetricsFixture, output: { ...projectMetricsFixture.output, data_issue_count: 2,
      data_issue_summary: [{ column: "产出记录", reason: "REJECTED_ROW", count: 1 }, { column: "工号", reason: "REJECTED_ROW", count: 1 }] },
  } : path.endsWith("/data-issues") ? { count: 2, items: [
    { key: "error:1:工号:2026-10-01", work_date: "2026-10-01", employee_no: "MCE00001234", person_name: "人员甲", column: "工号", reason: "REJECTED_ROW", error_code: "person_not_found", source_value: "MCE00001234", job_id: 3 },
    { key: "error:2:产出记录:2026-10-02", work_date: "2026-10-02", employee_no: "MCE00001235", person_name: "", column: "产出记录", reason: "REJECTED_ROW", error_code: "missing_person_name", source_value: "", job_id: 3 },
  ] } : { count: 0, items: [] }));
  mount();
  expect(await screen.findByText("产出记录：该行未通过同步校验，未参与本次统计（1 条）；工号：该行未通过同步校验，未参与本次统计（1 条）")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看数据异常" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText("该行未通过同步校验，未参与本次统计：工号未匹配人员主库，请核对工号或补齐人员资料")).toBeInTheDocument();
  expect(within(dialog).getByText("该行未通过同步校验，未参与本次统计：姓名为空，请补齐姓名")).toBeInTheDocument();
  expect(dialog).not.toHaveTextContent(/REJECTED_ROW|person_not_found|missing_person_name/);
});
it("shows the empty output overview while records use the same current source", async () => {
  mount();
  expect(await screen.findByText("人力投入")).toBeVisible();
  expect(screen.getAllByText("0").length).toBeGreaterThan(0);
  expect(screen.getByText("当前范围暂无产出明细")).toBeVisible();
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/output-records", expect.objectContaining({ params: { path: { project_id: 7 }, query: expect.objectContaining({ logical_source_id: "source-1" }) } })));
  expect(get.mock.calls.some(([path]) => path.endsWith("/effective"))).toBe(false);
  mount("attendance");
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith("/effective"))).toBe(true));
});
it("does not request denied output or attendance details", async () => {
  get.mockResolvedValue(ok({ ...projectMetricsFixture, output: null, attendance: null }));
  mount();
  expect(await screen.findByText("无权查看产出数据")).toBeVisible();
  expect(screen.queryByText("无权查看出勤数据")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "手动同步产出" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
});
it("clears loaded metrics when authority is revoked", async () => {
  mount(); await screen.findByText("人力投入");
  get.mockResolvedValue(ok({ ...projectMetricsFixture, output: null, attendance: null }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText("无权查看产出数据");
  expect(screen.queryByText("人力投入")).not.toBeInTheDocument();
});

it.each(["产出明细", "月度出勤"])("keeps the last result for the same filter after a transient failure in %s", async tab => {
  let responseStatus = 200;
  let name = "上次成功查询的人员";
  get.mockImplementation(async (path: string) => {
    if (responseStatus !== 200) return { error: { detail: "本次请求未完成" }, response: new Response(null, { status: responseStatus }) };
    if (path.endsWith("/metrics")) return ok(projectMetricsFixture);
    return ok({ count: 1, items: path.endsWith("/output-records")
      ? [outputFact({ person_name: name })]
      : [{ id: 1, name, person_category: "internal", values: { attendance_days: "2" } }] });
  });
  mount(tab === "月度出勤" ? "attendance" : "output");
  expect(await screen.findByText(name)).toBeVisible();

  responseStatus = 503;
  fireEvent.click(screen.getByRole("button", { name: "刷新数据" }));
  expect(await screen.findByText("统计刷新失败，显示此筛选条件下的上次结果")).toBeVisible();
  expect(await screen.findByText("明细刷新失败，显示此筛选条件下的上次结果")).toBeVisible();
  expect(screen.getByText(name)).toBeVisible();

  responseStatus = 200;
  name = "重试返回的人员";
  fireEvent.click(screen.getByRole("button", { name: "刷新数据" }));
  expect(await screen.findByText(name)).toBeVisible();
  expect(screen.queryByText(/刷新失败/)).not.toBeInTheDocument();

  responseStatus = 503;
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "人员范围" }));
  fireEvent.click(await screen.findByText("外部人员", { selector: ".ant-select-item-option-content" }));
  expect(await screen.findByText(/本次请求未完成/)).toBeVisible();
  expect(screen.queryByText(name)).not.toBeInTheDocument();
  expect(screen.queryByText("人力投入")).not.toBeInTheDocument();
});

it("clears saved summary and detail on denied refresh", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics")
    ? projectMetricsFixture
    : { count: 1, items: [outputFact({ person_name: "已失去权限的记录", normalized_fields: {} })] }));
  mount();
  await screen.findByText("已失去权限的记录");
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole("button", { name: "刷新数据" }));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeVisible();
  expect(screen.queryByText("已失去权限的记录")).not.toBeInTheDocument();
  expect(screen.queryByText("人力投入")).not.toBeInTheDocument();
});

it("shows issue counts and scoped issue details", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? {
    ...projectMetricsFixture,
    output: { ...projectMetricsFixture.output, warnings: ["UNKNOWN_PERSON_TYPE"], unknown_type_rows: 3, unknown_type_people: 2,
      metrics: { ...projectMetricsFixture.output!.metrics, internal_output: { value: "120", reason: "", partial: true } } },
  } : path.endsWith("/person-type-issues") ? { count: 1, items: [
    { id: 5, employee_no: "E005", person_name: "待核对人员", work_date: "2026-10-02", work_type: "质检", source_person_type: "外部", master_person_type: "INTERNAL", reason: "IDENTITY_CONFLICT" },
  ] } : { count: 0, items: [] }));
  mount();
  expect(await screen.findByText("3 条明细涉及 2 位人员，内部／外部身份待核对。")).toBeVisible();
  expect(screen.getByRole("button", { name: "查看待核对明细" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看待核对明细" }));
  // AntD uses the same test-only ID for Select and Modal; inspect the dialog's own title.
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).getByText("人员类型待核对")).toBeVisible());
  expect(await within(dialog).findByText("待核对人员")).toBeVisible();
  expect(within(dialog).getByText("源表与人员主库类型冲突")).toBeVisible();
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/metrics/person-type-issues", expect.objectContaining({ params: { path: { project_id: 7 }, query: expect.objectContaining({ attendance_month: expect.any(String), confirmation_status: "", offset: 0, limit: 20 }) } })));
  get.mockResolvedValue(ok({ ...projectMetricsFixture, output: null, attendance: null }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(await screen.findByText("无权查看产出数据")).toBeVisible();
});



it("applies one personnel scope to summary and both detail requests without resetting the month", async () => {
  get.mockImplementation(async (path: string, options: { params: { query: { person_scope: string } } }) => {
    const grouped = options.params.query.person_scope === "external";
    if (path.endsWith("/metrics")) {
      if (!grouped) return ok(projectMetricsFixture);
      return ok({
        ...projectMetricsFixture,
        output: {
          ...projectMetricsFixture.output,
          metrics: { external_output: { value: "32", reason: "" }, total_output: { value: "32", reason: "" } },
          people_count: 21, detail_count: 23, data_issue_count: 1,
        },
        attendance: { row_count: 21, people_count: 21, total_days: { value: "42", reason: "" } },
      });
    }
    if (path.endsWith("/output-records") && grouped) return ok({
      count: 1, items: [outputFact({ id: 9, person_name: "外部产出样例", person_category: "external",
        normalized_fields: { "产出量": "32", "出勤工时": "8", "项目结算工时": "6.5" }, quantity_unit: "条", effective_quantity: "32" })],
    });
    if (path.endsWith("/effective") && grouped) return ok({
      count: 21, items: [{ id: 10, name: "外部出勤样例", person_category: "external",
        values: { attendance_days: "2" }, effective_at: "2026-10-30T01:00:00Z" }],
    });
    if (path.endsWith("/data-issues") && grouped) return ok({ count: 1, items: [{ key: "fact:9:effective_quantity", work_date: "2026-10-01", employee_no: "E009", person_name: "外部异常样例", column: "有效产出量", reason: "MISSING_COLUMN", source_value: "", job_id: null }] });
    return ok({ count: 0, items: [] });
  });
  mount();
  await screen.findByText("人力投入");
  const initial = get.mock.calls.find(([path]) => path.endsWith("/metrics"))?.[1].params.query;
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "人员范围" }));
  const choices = await screen.findAllByText("外部人员");
  fireEvent.click(choices.find(el => el.classList.contains("ant-select-item-option-content"))!);
  expect(await screen.findByText("外部产出样例")).toBeVisible();
  expect(screen.getByRole("columnheader", { name: "结算工时" })).toBeVisible();
  expect(screen.queryByRole("columnheader", { name: "产出单位" })).not.toBeInTheDocument();
  expect(within(screen.getByRole("row", { name: /外部产出样例/ })).getByText("6.5")).toBeVisible();
  expect(screen.getByText("人力投入")).toBeVisible();
  expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/metrics$/), expect.objectContaining({
    params: { path: { project_id: 7 }, query: { ...initial, person_scope: "external" } },
  }));
  expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/output-records$/), expect.objectContaining({
    params: { path: { project_id: 7 }, query: expect.objectContaining({
      person_scope: "external", offset: 0,
    }) },
  }));
  fireEvent.click(screen.getByRole("button", { name: "查看数据异常" }));
  const issues = await screen.findByRole("dialog");
  expect(await within(issues).findByText("外部异常样例")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/metrics\/data-issues$/), expect.objectContaining({
    params: { path: { project_id: 7 }, query: expect.objectContaining({ person_scope: "external", offset: 0, limit: 20 }) },
  }));
  const navigate = vi.fn();
  const attendanceView = mount("attendance", navigate);
  const panel = within(attendanceView.getByRole("region", { name: "项目出勤" }));
  fireEvent.click(await panel.findByRole("button", { name: "查看 PM 月度出勤" }));
  expect(navigate).toHaveBeenCalledWith(`/attendance?month=${initial.attendance_month}&target_type=PROJECT&target_id=7`);
  expect(panel.queryByRole("button", { name: "配置产出表" })).not.toBeInTheDocument();
  fireEvent.mouseDown(panel.getByRole("combobox", { name: "人员范围" }));
  fireEvent.click(await screen.findByText("外部人员", { selector: ".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option-content" }));
  expect(await screen.findByText("外部出勤样例")).toBeVisible();
  expect(screen.getByText(/涉及 21 人.*合计 42 天/)).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/attendance/projects/{project_id}/effective", expect.objectContaining({
    params: { path: { project_id: 7 }, query: {
      month: initial.attendance_month, person_scope: "external", offset: 0, limit: 20,
    } },
  }));

});

it.each(["output", "attendance"] as const)("only requests %s detail when the other domain is denied", async only => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? {
    ...projectMetricsFixture,
    output: only === "output" ? projectMetricsFixture.output : null,
    attendance: only === "attendance" ? projectMetricsFixture.attendance : null,
  } : { count: 0, items: [] }));
  mount(only);
  const allowed = only === "output" ? "/output-records" : "/effective";
  const denied = only === "output" ? "/effective" : "/output-records";
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith(allowed))).toBe(true));
  expect(get.mock.calls.some(([path]) => path.endsWith(denied))).toBe(false);
});

it("aggregates every output page by person before opening the audited daily history", async () => {
  const facts = Array.from({ length: 101 }, (_, index) => outputFact({
    id: index + 1, person_key: "person-history", person_name: "跨页人员", employee_no: "E021",
    source_record_key: "history-" + index, work_date: index < 100 ? "2026-10-20" : "2026-10-19",
    normalized_fields: { "产出量": "0.1", "出勤工时": "0.2", "项目结算工时": "0.15" },
    effective_quantity: "0.08",
  }));
  const summary = outputFact({ id: 199, record_kind: "SUMMARY", person_key: "", person_name: "",
    normalized_fields: { "产出量": "900" }, effective_quantity: "900" });
  const records = [...facts, summary];
  get.mockImplementation(async (path: string, options: { params: { query: { offset?: number; limit?: number } } }) => {
    if (path.endsWith("/metrics")) return ok(projectMetricsFixture);
    const { offset = 0, limit = 100 } = options.params.query;
    const selected = path.includes("/output-people/") ? facts : records;
    return ok({ count: selected.length, items: selected.slice(offset, offset + limit) });
  });
  mount();
  const person = await screen.findByRole("button", { name: "跨页人员" });
  const row = within(person.closest("tr")!);
  for (const amount of ["10.1", "8.08", "20.2", "15.15"]) expect(row.getByText(amount)).toBeVisible();
  expect(screen.getAllByRole("button", { name: "跨页人员" })).toHaveLength(1);
  expect(screen.queryByText("900")).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/output-records$/), expect.objectContaining({
    params: { path: { project_id: 7 }, query: expect.objectContaining({
      logical_source_id: "source-1", offset: 100, limit: 100,
      person_scope: "all", confirmation_status: "",
    }) },
  }));
  expect(get.mock.calls.some(([path]) => path.includes("/output-people/"))).toBe(false);
  fireEvent.click(person);
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).getByText("跨页人员 · 每日产量")).toBeVisible());
  expect(await within(dialog).findByText("2026-10-20")).toBeVisible();
  expect(await within(dialog).findByText("2026-10-19")).toBeVisible();
  const dailyRows = within(dialog).getAllByRole("row").slice(1);
  expect(dailyRows).toHaveLength(2);
  const firstDay = dailyRows.find(row => row.textContent?.includes("2026-10-20"))!;
  for (const amount of ["10", "8", "20", "15"]) expect(within(firstDay).getByText(amount)).toBeVisible();
  const requestsBeforeSwitch = get.mock.calls.length;
  fireEvent.click(within(dialog).getByText("产量趋势"));
  expect(await within(dialog).findByRole("img", { name: "每日总产量与有效产量趋势" })).toBeVisible();
  expect(within(dialog).queryByRole("table")).not.toBeInTheDocument();
  fireEvent.click(within(dialog).getByText("明细表"));
  expect(within(dialog).getByText("2026-10-20")).toBeVisible();
  expect(get.mock.calls).toHaveLength(requestsBeforeSwitch);
  expect(within(dialog).queryByText("900")).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects/{project_id}/output-people/{person_key}/records",
    expect.objectContaining({ params: { path: { project_id: 7, person_key: "person-history" },
      query: expect.objectContaining({ logical_source_id: "source-1", offset: 0, limit: 100,
        confirmation_status: "" }) } }),
  );
  expect(get).toHaveBeenCalledWith(expect.stringContaining("/output-people/"), expect.objectContaining({
    params: expect.objectContaining({ query: expect.objectContaining({ offset: 100, limit: 100 }) }),
  }));
  for (const [path, options] of get.mock.calls) {
    if (!path.endsWith("/records") && !path.endsWith("/output-records")) continue;
    expect(options.params.query).not.toHaveProperty("date_from");
    expect(options.params.query).not.toHaveProperty("date_to");
  }
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("shows a restricted person's aggregate without offering their daily history", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? projectMetricsFixture :
    { count: 1, items: [outputFact({ person_name: "受限人员", can_view_person: false, person_view_reason: "未获逐人明细授权" })] }));
  mount();
  expect(await screen.findByText("受限人员")).toBeVisible();
  expect(screen.queryByRole("button", { name: "受限人员" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.includes("/output-people/"))).toBe(false);
});

it("starts with all output dates and clears an explicitly selected range", async () => {
  mount();
  await screen.findByText("人力投入");
  const initialMetrics = get.mock.calls.find(([path]) => path.endsWith("/metrics"))?.[1].params.query;
  expect(initialMetrics).not.toHaveProperty("date_from");
  expect(initialMetrics).not.toHaveProperty("date_to");
  const rangeInputs = screen.getAllByRole("textbox", { name: "产出日期范围" });
  const from = rangeInputs[0];
  const to = rangeInputs[1];
  fireEvent.change(from, { target: { value: "2026-10-01" } });
  fireEvent.keyDown(from, { key: "Enter" });
  fireEvent.change(to, { target: { value: "2026-10-31" } });
  fireEvent.keyDown(to, { key: "Enter" });
  await waitFor(() => expect(get.mock.calls.some(([path, options]) => path.endsWith("/metrics") && options.params.query.date_from === "2026-10-01" && options.params.query.date_to === "2026-10-31")).toBe(true));
  fireEvent.change(from, { target: { value: "" } });
  fireEvent.change(to, { target: { value: "" } });
  fireEvent.keyDown(to, { key: "Enter" });
  await waitFor(() => expect(get.mock.calls.some(([path, options]) => path.endsWith("/metrics") && !Object.hasOwn(options.params.query, "date_from") && !Object.hasOwn(options.params.query, "date_to"))).toBe(true));
});

it("opens the existing source configuration modal and refreshes after saving", async () => {
  const config = { quantity_basis: "OUTPUT", metric_version: 0, field_mapping: {}, schema_status: "NOT_READ", schema_error_code: "", sync_ready: false, document_id: "", table_id: "", view_id: "", resource_kind: "", logical_source_id: "", kind: "FEISHU", status: "UNCONFIGURED", missing_columns: [], present_columns: [], validated_at: null, file_id: null, file_name: "", sheet_name: "", project_id: 7, version: 3, table_url: "", can_edit: true, collection_status: "NOT_CONNECTED" };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? projectMetricsFixture : path.endsWith("/output-config") ? config : { count: 0, items: [] }));
  mount();
  await screen.findByText("人力投入");
  fireEvent.click(screen.getByRole("button", { name: "配置产出表" }));
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith("/output-config"))).toBe(true));
  expect(await screen.findByLabelText("飞书产出表格链接")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/output-config", expect.objectContaining({ params: { path: { project_id: 7 } } }));
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://company.feishu.cn/base/abc?table=tbl1&view=vew1" } });
  expect(screen.getByRole("button", { name: "跳过预览直接保存" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "跳过预览直接保存" }));
  await waitFor(() => expect(put).toHaveBeenCalled());
  await waitFor(() => expect(screen.queryByLabelText("飞书产出表格链接")).not.toBeInTheDocument());
});

it.each(["OUTPUT", "EFFECTIVE"])("cycles effective efficiency by work type with %s quantity totals", async basis => {
  const facts = [outputFact(), outputFact({ id: 2, work_type: "复核", confirmation_status: "待确认", effective_quantity: "60",
    normalized_fields: { "产出量": "72", "出勤工时": "8" } })];
  get.mockImplementation(async (path, options) => {
    if (path.endsWith("/metrics")) return ok({ ...projectMetricsFixture, output: { ...projectMetricsFixture.output, quantity_basis: basis, metrics: { ...projectMetricsFixture.output!.metrics, efficiency: { value: null, reason: "MIXED_WORK_TYPES", partial: false } } } });
    const items = options.params.query.confirmation_status ? facts.slice(1) : facts;
    return ok({ items, count: items.length });
  });
  mount();
  const card = (await screen.findByRole("heading", { name: "有效人效" })).closest("section")!;
  expect(card).toHaveTextContent("0.38");
  fireEvent.click(within(card).getByRole("button", { name: "下一个工作类型" }));
  expect(card).toHaveTextContent("复核");
  expect(card).toHaveTextContent("7.5 有效产量 / 小时");
  expect(screen.getByRole("heading", { name: basis === "EFFECTIVE" ? "总有效产量" : "总产量" }).closest("section")).toHaveTextContent("10");
  expect(screen.queryByRole("button", { name: "查看产值明细" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/cost-profit"))).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "查看待确认产出" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringMatching(/output-records$/), expect.objectContaining({
    params: expect.objectContaining({ query: expect.objectContaining({ confirmation_status: "待确认" }) }),
  })));
  expect(await screen.findByRole("heading", { name: "有效人效" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "下一个工作类型" })).not.toBeInTheDocument();
});

it.each([
  ["EFFECTIVE", "7.5", "60", "8", "7.5"],
  ["OUTPUT", "9", "60", "8", "7.5"],
  ["OUTPUT", "9", "0", "8", "0"],
  ["OUTPUT", "9", null, "8", "—"],
  ["OUTPUT", null, "60", "0", "—"],
])("shows effective efficiency for %s when the API returns %s and effective quantity is %s", async (basis, value, effective, hours, expected) => {
  const output = projectMetricsFixture.output!;
  const fact = outputFact({ effective_quantity: effective, normalized_fields: { "产出量": "72", "出勤工时": hours } });
  get.mockImplementation(async path => ok(path.endsWith("/metrics")
    ? { ...projectMetricsFixture, output: { ...output, quantity_basis: basis, metrics: {
      ...output.metrics, efficiency: { value, reason: "", partial: false },
    } } } : { count: 1, items: [fact] }));
  mount();
  const card = (await screen.findByRole("heading", { name: "有效人效" })).closest("section")!;
  expect(card.querySelector("strong")).toHaveTextContent(expected + " 有效产量 / 小时");
});

it("suppresses every work type when the backend reports incomplete efficiency", async () => {
  const output = projectMetricsFixture.output!;
  get.mockImplementation(async path => ok(path.endsWith("/metrics")
    ? { ...projectMetricsFixture, output: { ...output, metrics: { ...output.metrics,
      efficiency: { value: null, reason: "INCOMPLETE_EFFICIENCY", partial: false } } } }
    : { count: 2, items: [outputFact(), outputFact({ id: 2, work_type: "复核" })] }));
  mount();
  const card = (await screen.findByRole("heading", { name: "有效人效" })).closest("section")!;
  expect(card).toHaveTextContent("产量或工时数据不完整");
  fireEvent.click(within(card).getByRole("button", { name: "下一个工作类型" }));
  expect(card.querySelector("strong")).toHaveTextContent("—");
  expect(card).toHaveTextContent("产量或工时数据不完整");
});
