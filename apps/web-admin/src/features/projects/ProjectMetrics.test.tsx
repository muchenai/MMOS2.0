import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectMetrics } from "./ProjectMetrics";
import { projectMetricsFixture } from "../../test/projectMetricsFixture";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { get.mockReset(); get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? projectMetricsFixture : { count: 0, items: [] })); });
const mount = () => render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><ProjectMetrics projectId={7} navigate={vi.fn()} onDocuments={vi.fn()} /></AppProviders></ConfigProvider>);
it("labels the selected effective quantity basis and offers numeric issue details", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? {
    ...projectMetricsFixture, output: { ...projectMetricsFixture.output, quantity_basis: "EFFECTIVE", data_issue_count: 1,
      data_issue_summary: [{ column: "有效产出量", reason: "MISSING_COLUMN", count: 1 }] },
  } : path.endsWith("/data-issues") ? { count: 1, items: [{ key: "fact:1:effective_quantity", work_date: "2026-10-01", employee_no: "E1", person_name: "人员甲", column: "有效产出量", reason: "MISSING_COLUMN", source_value: "", job_id: null }] } : { count: 0, items: [] }));
  mount();
  expect(await screen.findByText("总有效产量")).toBeVisible();
  expect(screen.getByText("有效人效")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看数据异常" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText("人员甲")).toBeInTheDocument();
  expect(within(dialog).getByText("缺少对应列或字段映射")).toBeInTheDocument();
});
it("shows zero and explains missing values while records use the same current source", async () => {
  mount();
  expect(await screen.findByText("内部产量")).toBeVisible();
  expect(screen.getAllByText("0").length).toBeGreaterThan(0);
  expect(screen.getAllByText("源表字段缺失或数值不完整").length).toBeGreaterThan(0);
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/output-records", expect.objectContaining({ params: { path: { project_id: 7 }, query: expect.objectContaining({ logical_source_id: "source-1", date_from: "2026-10-01", date_to: "2026-10-31" }) } })));
  expect(get.mock.calls.some(([path]) => path.endsWith("/effective"))).toBe(false);
  fireEvent.click(screen.getByRole("tab", { name: "月度出勤" }));
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith("/effective"))).toBe(true));
});
it("does not request denied output or attendance details", async () => {
  get.mockResolvedValue(ok({ ...projectMetricsFixture, output: null, attendance: null }));
  mount();
  expect(await screen.findByText("无权查看产出数据")).toBeVisible();
  expect(screen.getByText("无权查看出勤数据")).toBeVisible();
  expect(screen.queryByRole("button", { name: "手动同步产出" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
});
it("clears loaded metrics when authority is revoked", async () => {
  mount(); await screen.findByText("内部产量");
  get.mockResolvedValue(ok({ ...projectMetricsFixture, output: null, attendance: null }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText("无权查看产出数据");
  expect(screen.queryByText("内部产量")).not.toBeInTheDocument();
});

it.each(["产出明细", "月度出勤"])("keeps the last result for the same filter after a transient failure in %s", async tab => {
  let responseStatus = 200;
  let name = "上次成功查询的人员";
  get.mockImplementation(async (path: string) => {
    if (responseStatus !== 200) return { error: { detail: "本次请求未完成" }, response: new Response(null, { status: responseStatus }) };
    if (path.endsWith("/metrics")) return ok(projectMetricsFixture);
    return ok({ count: 1, items: [{
      id: 1, name, person_name: name, person_category: "internal", values: { attendance_days: "2" }, normalized_fields: { "产出量": "3" },
    }] });
  });
  mount();
  fireEvent.click(await screen.findByRole("tab", { name: tab }));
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
  expect(screen.queryByText("内部产量")).not.toBeInTheDocument();
});

it("clears saved summary and detail on denied refresh", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics")
    ? projectMetricsFixture
    : { count: 1, items: [{ id: 1, person_name: "已失去权限的记录", normalized_fields: {} }] }));
  mount();
  await screen.findByText("已失去权限的记录");
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole("button", { name: "刷新数据" }));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeVisible();
  expect(screen.queryByText("已失去权限的记录")).not.toBeInTheDocument();
  expect(screen.queryByText("内部产量")).not.toBeInTheDocument();
});

it("shows issue counts, known subtotals and scoped issue details", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? {
    ...projectMetricsFixture,
    output: { ...projectMetricsFixture.output, warnings: ["UNKNOWN_PERSON_TYPE"], unknown_type_rows: 3, unknown_type_people: 2,
      metrics: { ...projectMetricsFixture.output!.metrics, internal_output: { value: "120", reason: "", partial: true } } },
  } : path.endsWith("/person-type-issues") ? { count: 1, items: [
    { id: 5, employee_no: "E005", person_name: "待核对人员", work_date: "2026-10-02", work_type: "质检", source_person_type: "外部", master_person_type: "INTERNAL", reason: "IDENTITY_CONFLICT" },
  ] } : { count: 0, items: [] }));
  mount();
  expect(await screen.findByText("3 条明细涉及 2 位人员，内部／外部身份待核对。")).toBeVisible();
  expect(screen.getByText("120")).toBeVisible();
  expect(screen.getByText("已知数据小计，未含待核对或异常记录")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看待核对明细" }));
  // AntD uses the same test-only ID for Select and Modal; inspect the dialog's own title.
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).getByText("人员类型待核对")).toBeVisible());
  expect(await within(dialog).findByText("待核对人员")).toBeVisible();
  expect(within(dialog).getByText("源表与人员主库类型冲突")).toBeVisible();
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/metrics/person-type-issues", expect.objectContaining({ params: { path: { project_id: 7 }, query: { month: expect.any(String), confirmation_status: "", offset: 0, limit: 20 } } })));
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
      count: 23, items: [{ id: 9, person_name: "外部产出样例", person_category: "external",
        normalized_fields: { "产出量": "32" }, quantity_unit: "条", effective_quantity: "32" }],
    });
    if (path.endsWith("/effective") && grouped) return ok({
      count: 21, items: [{ id: 10, name: "外部出勤样例", person_category: "external",
        values: { attendance_days: "2" }, effective_at: "2026-10-30T01:00:00Z" }],
    });
    if (path.endsWith("/data-issues") && grouped) return ok({ count: 1, items: [{ key: "fact:9:effective_quantity", work_date: "2026-10-01", employee_no: "E009", person_name: "外部异常样例", column: "有效产出量", reason: "MISSING_COLUMN", source_value: "", job_id: null }] });
    return ok({ count: 0, items: [] });
  });
  mount();
  await screen.findByText("内部产量");
  const initial = get.mock.calls.find(([path]) => path.endsWith("/metrics"))?.[1].params.query;
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "人员范围" }));
  const choices = await screen.findAllByText("外部人员");
  fireEvent.click(choices.find(el => el.classList.contains("ant-select-item-option-content"))!);
  expect(await screen.findByText("外部产出样例")).toBeVisible();
  expect(screen.queryByText("内部产量")).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/metrics$/), expect.objectContaining({
    params: { path: { project_id: 7 }, query: { ...initial, person_scope: "external" } },
  }));
  expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/output-records$/), expect.objectContaining({
    params: { path: { project_id: 7 }, query: expect.objectContaining({
      person_scope: "external", date_from: "2026-10-01", date_to: "2026-10-31", offset: 0,
    }) },
  }));
  fireEvent.click(screen.getByRole("tab", { name: "月度出勤" }));
  expect(await screen.findByText("外部出勤样例")).toBeVisible();
  expect(screen.getByText(/涉及 21 人.*合计 42 天/)).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/effective$/), expect.objectContaining({
    params: { path: { project_id: 7 }, query: expect.objectContaining({
      month: initial.month, person_scope: "external", offset: 0,
    }) },
  }));
  fireEvent.click(screen.getByRole("button", { name: "查看数据异常" }));
  const issues = await screen.findByRole("dialog");
  expect(await within(issues).findByText("外部异常样例")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/metrics\/data-issues$/), expect.objectContaining({
    params: { path: { project_id: 7 }, query: expect.objectContaining({ month: initial.month, person_scope: "external", offset: 0, limit: 20 }) },
  }));
});

it.each(["output", "attendance"] as const)("only requests %s detail when the other domain is denied", async only => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? {
    ...projectMetricsFixture,
    output: only === "output" ? projectMetricsFixture.output : null,
    attendance: only === "attendance" ? projectMetricsFixture.attendance : null,
  } : { count: 0, items: [] }));
  mount();
  const allowed = only === "output" ? "/output-records" : "/effective";
  const denied = only === "output" ? "/effective" : "/output-records";
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith(allowed))).toBe(true));
  expect(get.mock.calls.some(([path]) => path.endsWith(denied))).toBe(false);
});
