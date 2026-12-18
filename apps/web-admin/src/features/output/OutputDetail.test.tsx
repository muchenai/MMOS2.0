import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { OutputDetail } from "./OutputDetail";
import { OutputPersonDetail } from "./OutputPersonDetail";
import { OutputFacts } from "./OutputFacts";
import OutputPage from "./OutputPage";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import type { Schema } from "../projects/api";
import { ApiError } from "../projects/api";
const mocks = vi.hoisted(() => ({
  project: vi.fn(),
  config: vi.fn(),
  records: vi.fn(),
  summary: vi.fn(),
  person: vi.fn(),
  workspace: vi.fn(),
  jobs: vi.fn(),
}));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  outputApi: mocks,
}));
const project: Schema["OutputProjectDetail"] = {
  project_id: 12,
  project_code: "P12",
  project_name: "语音标注",
  can_view_output: true,
  can_sync: false,
  can_bypass_backfill: false,
  source_status: "CONFIGURED",
  source_version: 1,
  logical_source_id: "current",
  today: "2026-10-14",
  recent_date_from: "2026-09-30",
  active_job: null,
};
const row: Schema["OutputFactOut"] = {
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
  normalized_fields: { 姓名: "张三", 产出量: "5", 优秀绩效: "完整字段可见" },
  missing_columns: [],
  source_record_key: "r1",
  logical_source_id: "retired",
  updated_at: "2026-10-14T10:00:00+08:00",
};

it("keeps same-person same-day rows separate and exposes task and support notes", async () => {
  localStorage.clear();
  const rows = [
    { ...row, normalized_fields: { 出勤工时: "4", 子任务名称: "金融质检", 备注: "常规" } },
    { ...row, id: 3, normalized_fields: { 出勤工时: "4", 子任务名称: "金融质检", 备注: "支援任务" } },
  ];
  render(<AppProviders><OutputFacts rows={rows} count={2} page={1} onPage={vi.fn()} currentSource="retired" /></AppProviders>);
  expect(screen.getAllByText("张三")).toHaveLength(2);
  expect(screen.getByText("支援任务")).toBeVisible();
  expect(screen.getAllByText("金融质检").length).toBeGreaterThan(0);
});
beforeEach(() => {
  sessionStorage.clear();
  vi.clearAllMocks();
  localStorage.clear();
  mocks.project.mockReset().mockResolvedValue(project);
  mocks.workspace.mockResolvedValue({ items: [{ incomplete_metrics: [] }] });
  mocks.records.mockResolvedValue({
    count: 21,
    items: [
      row,
      {
        ...row,
        id: 2,
        person_key: "",
        person_name: "",
        person_type: "项目汇总",
        record_kind: "SUMMARY",
        can_view_person: false,
        person_view_reason: "汇总行不可查看人员",
        logical_source_id: "current",
      },
    ],
  });
  mocks.person.mockResolvedValue({ count: 1, items: [row] });
  mocks.summary.mockResolvedValue({
    project_id: 12,
    totals: { output_quantity: "5" },
    basis: "DETAIL_ONLY",
    detail_count: 1,
    summary_count: 0,
    error_code: "",
  });
  mocks.jobs.mockResolvedValue({ count: 0, items: [] });
});
it("keeps the unsaved source link during same-project polling and clears it on denial", async () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  const running = { ...project, active_job: { id: 13, status: "RUNNING" } };
  let finishPoll!: (value: typeof running) => void;
  mocks.project.mockResolvedValueOnce(running)
    .mockReturnValueOnce(new Promise<typeof running>(resolve => { finishPoll = resolve; }))
    .mockRejectedValueOnce(new Error("项目刷新失败"))
    .mockRejectedValueOnce(new ApiError(403, "产出权限已撤销"));
  mocks.config.mockResolvedValue({
    kind: "FEISHU", status: "UNCONFIGURED", missing_columns: [], present_columns: [], validated_at: null,
    file_id: null, file_name: "", sheet_name: "", project_id: 12, version: 3, table_url: "", can_edit: true,
    collection_status: "NOT_CONNECTED", field_mapping: {},
  });
  const view = render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <OutputDetail projectId={12} canConfigure navigate={vi.fn()} />
  </ConfigProvider></AppProviders>);
  try {
    await act(async () => {});
    fireEvent.click(screen.getByRole("tab", { name: "来源配置" }));
    await act(async () => {});
    fireEvent.click(screen.getByRole("button", { name: "配置产出表" }));
    await act(async () => {});
    const link = screen.getByLabelText("飞书产出表格链接");
    const draft = "https://tenant.feishu.cn/sheets/draft?sheet=s1";
    fireEvent.change(link, { target: { value: draft } });
    await act(async () => { await vi.advanceTimersByTimeAsync(50); });
    expect(screen.getByText("有未保存的修改")).toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(mocks.project).toHaveBeenCalledTimes(2);
    expect(screen.queryByLabelText("飞书产出表格链接")).toBe(link);
    await act(async () => { finishPoll({ ...running }); });
    expect(screen.getByLabelText("飞书产出表格链接")).toHaveValue(draft);
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(screen.getByText("项目刷新失败")).toBeInTheDocument();
    expect(screen.getByLabelText("飞书产出表格链接")).toHaveValue(draft);
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(screen.queryByLabelText("飞书产出表格链接")).not.toBeInTheDocument();
    expect(screen.getByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  } finally {
    view.unmount();
    vi.useRealTimers();
  }
});

it.each(["project", "person"])("exposes quality and external category source fields in the %s detail entry", async (entry) => {
  const sourceRow = { ...row, normalized_fields: { 质检通过量: "0", 外部人员类型: "供应商" } };
  mocks.records.mockResolvedValue({ count: 1, items: [sourceRow] });
  mocks.person.mockResolvedValue({ count: 1, items: [sourceRow] });
  render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
      {entry === "project" ? <OutputDetail projectId={12} navigate={vi.fn()} /> : <OutputPersonDetail projectId={12} personKey={row.person_key} navigate={vi.fn()} />}
      </ConfigProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "全部字段" }));
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).getByRole("row", { name: "质检通过量 0" })).toBeVisible());
  expect(within(dialog).getByRole("row", { name: "外部人员类型 供应商" })).toBeVisible();
});
it("keeps summary nonclickable, external names clickable, labels retired history and requests filters/pages", async () => {
  const navigate = vi.fn();
  render(
    <AppProviders>
      <OutputDetail projectId={12} navigate={navigate} />
    </AppProviders>,
  );
  await screen.findByText("张三");
  expect(screen.getByText("历史来源")).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "项目汇总" }),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "张三" }));
  expect(navigate).toHaveBeenCalledWith(
    "/outputs/projects/12/people/external%3A12%3A%E5%BC%A0%E4%B8%89?logical_source_id=retired",
  );
  fireEvent.change(screen.getByLabelText("产出开始日期"), {
    target: { value: "2026-10-01" },
  });
  await waitFor(() =>
    expect(mocks.records).toHaveBeenLastCalledWith(
      12,
      expect.objectContaining({ date_from: "2026-10-01", offset: 0 }),
      expect.any(AbortSignal),
    ),
  );
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() =>
    expect(mocks.records).toHaveBeenLastCalledWith(
      12,
      expect.objectContaining({ offset: 20 }),
      expect.any(AbortSignal),
    ),
  );
  expect(
    screen.queryByRole("button", { name: "同步产出" }),
  ).not.toBeInTheDocument();
});
it("person detail defaults to all normal history, shows canonical details without member actions", async () => {
  render(
    <AppProviders>
      <OutputPersonDetail
        projectId={12}
        personKey={row.person_key}
        navigate={vi.fn()}
      />
    </AppProviders>,
  );
  await screen.findByText("张三");
  expect(mocks.person).toHaveBeenCalledWith(
    12,
    row.person_key,
    { offset: 0, limit: 20 },
    expect.any(AbortSignal),
  );
  fireEvent.click(screen.getByRole("button", { name: "全部字段" }));
  await screen.findByText("完整字段可见");
  expect(
    screen.queryByRole("button", { name: /确认产出|创建成员/ }),
  ).not.toBeInTheDocument();
});

it("requests person history within the clicked logical source", async () => {
  render(<AppProviders><OutputPersonDetail projectId={12} personKey={row.person_key} logicalSourceId="retired" navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("张三");
  expect(mocks.person).toHaveBeenCalledWith(12, row.person_key, { offset: 0, limit: 20, logical_source_id: "retired" }, expect.any(AbortSignal));
});

it("reads the source scope from a bookmarked person route", async () => {
  const path = `/outputs/projects/12/people/${encodeURIComponent(row.person_key)}`;
  window.history.replaceState(null, "", `${path}?logical_source_id=retired`);
  try {
    render(<AppProviders><OutputPage path={path} navigate={vi.fn()} /></AppProviders>);
    await screen.findByText("张三");
    expect(mocks.person).toHaveBeenCalledWith(12, row.person_key, { offset: 0, limit: 20, logical_source_id: "retired" }, expect.any(AbortSignal));
  } finally {
    window.history.replaceState(null, "", "/");
  }
});
it("clears protected facts on permission events and ignores late requests", async () => {
  let late!: (value: unknown) => void;
  mocks.records.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        late = resolve;
      }),
  );
  const view = render(
    <AppProviders>
      <OutputDetail projectId={12} navigate={vi.fn()} />
    </AppProviders>,
  );
  await waitFor(() => expect(mocks.records).toHaveBeenCalled());
  mocks.project.mockRejectedValue(Error("权限变更"));
  await act(async () =>
    window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)),
  );
  late({ count: 1, items: [row] });
  await screen.findByText("权限变更");
  expect(screen.queryByText("张三")).not.toBeInTheDocument();
  view.unmount();
});

it("shows business Chinese summary labels without coercing exact decimal strings", async () => {
  mocks.summary.mockResolvedValue({
    project_id: 12,
    totals: {
      output_quantity: "123456789012345678.123456",
      effective_quantity: "4.500000",
      attendance_hours: "8.000000",
      settlement_hours: "7.000000",
      target_quantity: "6.000000",
      inspected_quantity: "3.000000",
      rework_quantity: "2.000000",
      accuracy: "0.950000",
      trial_cost: "10.000000",
    },
    basis: "DETAIL_ONLY",
    detail_count: 1,
    summary_count: 0,
    error_code: "",
  });
  render(
    <AppProviders>
      <OutputDetail projectId={12} navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByText("123456789012345678.123456");
  expect(screen.queryByText("output_quantity")).not.toBeInTheDocument();
  expect(screen.queryByText("effective_quantity")).not.toBeInTheDocument();
  for (const label of [
    "产出量",
    "有效产出量",
    "出勤工时",
    "项目结算工时",
    "目标产量",
    "被抽检量",
    "返修量",
    "准确率",
    "试标成本",
  ])
    expect(screen.getAllByText(label).length).toBeGreaterThan(0);
  expect(screen.getByText("4.500000")).toBeInTheDocument();
});

it("offers browser column configuration and keeps unknown membership and pending quantities empty", async () => {
  render(
    <AppProviders>
      <OutputDetail projectId={12} navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByText("张三");
  expect(screen.getByRole("button", { name: "列配置" })).toBeVisible();
  expect(screen.getByRole("columnheader", { name: "是否在项" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "列配置" }));
  expect(await screen.findByLabelText("显示列：出勤工时")).toBeChecked();
  fireEvent.click(screen.getByLabelText("显示列：出勤工时"));
  expect(
    screen.queryByRole("columnheader", { name: "出勤工时" }),
  ).not.toBeInTheDocument();
  expect(
    JSON.parse(localStorage.getItem("mmos.output.columns.v1") || "[]"),
  ).not.toContain("出勤工时");
  localStorage.removeItem("mmos.output.columns.v1");
});

it("masks incomplete detail summary rather than presenting partial known totals as complete", async () => {
  mocks.workspace.mockResolvedValue({
    items: [{ incomplete_metrics: ["output_quantity"] }],
  });
  mocks.summary.mockResolvedValue({
    project_id: 12,
    totals: { output_quantity: "999", effective_quantity: "0" },
    basis: "DETAIL_ONLY",
    detail_count: 1,
    summary_count: 0,
    error_code: "",
  });
  render(
    <AppProviders>
      <OutputDetail projectId={12} navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByText("张三");
  expect(screen.queryByText("999")).not.toBeInTheDocument();
  expect(screen.getByText("0")).toBeVisible();
});

it.each([undefined, "2026-10-01"])(
  "uses resolved displayed detail dates for sync when start is %s",
  async (start) => {
    mocks.project.mockResolvedValue({ ...project, can_sync: true });
    render(
      <AppProviders>
        <OutputDetail projectId={12} navigate={vi.fn()} />
      </AppProviders>,
    );
    await screen.findByText("张三");
    if (start) {
      fireEvent.change(screen.getByLabelText("产出开始日期"), {
        target: { value: start },
      });
      await screen.findByText("张三");
    }
    expect(screen.getByLabelText("产出开始日期")).toHaveValue(
      start || "2026-09-29",
    );
    expect(screen.getByLabelText("产出结束日期")).toHaveValue("2026-10-13");
    fireEvent.click(screen.getByRole("button", { name: "同步产出" }));
    expect(await screen.findByLabelText("开始日期")).toHaveValue(
      start || project.recent_date_from,
    );
    expect(screen.getByLabelText("结束日期")).toHaveValue(
      start ? "2026-10-13" : project.today,
    );
  },
);

it("defaults to recent 15 days excluding today, restores defaults on clear, and preserves time-descending rows", async () => {
  mocks.records.mockResolvedValue({
    count: 3,
    items: [
      { ...row, id: 30, work_date: "2026-10-13", person_name: "最新记录" },
      { ...row, id: 20, work_date: "2026-10-05", person_name: "中间记录" },
      { ...row, id: 10, work_date: "2026-09-29", person_name: "最早记录" },
    ],
  });
  render(
    <AppProviders>
      <OutputDetail projectId={12} navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByText("最新记录");
  expect(screen.getByLabelText("产出开始日期")).toHaveValue("2026-09-29");
  expect(screen.getByLabelText("产出结束日期")).toHaveValue("2026-10-13");
  expect(mocks.records).toHaveBeenCalledWith(
    12,
    expect.objectContaining({ date_from: "2026-09-29", date_to: "2026-10-13" }),
    expect.any(AbortSignal),
  );
  expect(mocks.summary).toHaveBeenCalledWith(
    12,
    { date_from: "2026-09-29", date_to: "2026-10-13" },
    expect.any(AbortSignal),
  );
  expect(mocks.workspace).toHaveBeenCalledWith(
    expect.objectContaining({ project_id: 12, date_from: "2026-09-29", date_to: "2026-10-13" }),
    expect.any(AbortSignal),
  );
  const bodyRows = Array.from(document.querySelectorAll("tbody tr.ant-table-row"));
  expect(bodyRows.map((tr) => tr.querySelector("td")?.textContent)).toEqual([
    "2026-10-13",
    "2026-10-05",
    "2026-09-29",
  ]);
  fireEvent.change(screen.getByLabelText("产出结束日期"), {
    target: { value: "2026-10-14" },
  });
  await waitFor(() =>
    expect(mocks.records).toHaveBeenLastCalledWith(
      12,
      expect.objectContaining({ date_from: "2026-09-29", date_to: "2026-10-14" }),
      expect.any(AbortSignal),
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() =>
    expect(mocks.records).toHaveBeenLastCalledWith(
      12,
      expect.objectContaining({ date_from: "2026-09-29", date_to: "2026-10-13" }),
      expect.any(AbortSignal),
    ),
  );
  expect(screen.getByLabelText("产出开始日期")).toHaveValue("2026-09-29");
  expect(screen.getByLabelText("产出结束日期")).toHaveValue("2026-10-13");
});

it("keeps an end-first date edit recoverable without querying or syncing a reversed range", async () => {
  mocks.project.mockResolvedValue({ ...project, can_sync: true });
  mocks.workspace.mockImplementation(async (query) => {
    if (query.date_from > query.date_to)
      throw new ApiError(422, "结束日期不能早于开始日期");
    return { items: [{ incomplete_metrics: [] }] };
  });
  render(
    <AppProviders>
      <OutputDetail projectId={12} navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByText("张三");
  const requests = mocks.workspace.mock.calls.length;
  fireEvent.change(screen.getByLabelText("产出结束日期"), {
    target: { value: "2026-09-28" },
  });
  expect(await screen.findByText("结束日期不能早于开始日期")).toBeVisible();
  expect(screen.getByLabelText("产出开始日期")).toHaveValue("2026-09-29");
  expect(screen.getByLabelText("产出结束日期")).toHaveValue("2026-09-28");
  expect(screen.getByRole("button", { name: "同步产出" })).toBeDisabled();
  expect(screen.queryByText("当前来源汇总")).not.toBeInTheDocument();
  expect(screen.queryByText("张三")).not.toBeInTheDocument();
  expect(mocks.workspace).toHaveBeenCalledTimes(requests);

  fireEvent.change(screen.getByLabelText("产出开始日期"), {
    target: { value: "2026-09-27" },
  });
  await screen.findByText("张三");
  expect(mocks.workspace).toHaveBeenLastCalledWith(
    expect.objectContaining({ date_from: "2026-09-27", date_to: "2026-09-28" }),
    expect.any(AbortSignal),
  );
  expect(mocks.records).toHaveBeenLastCalledWith(
    12,
    expect.objectContaining({ date_from: "2026-09-27", date_to: "2026-09-28" }),
    expect.any(AbortSignal),
  );
  fireEvent.click(screen.getByRole("button", { name: "同步产出" }));
  expect(await screen.findByLabelText("开始日期")).toHaveValue("2026-09-27");
  expect(screen.getByLabelText("结束日期")).toHaveValue("2026-09-28");
});

it("repairs a range moved forward by changing start before end", async () => {
  mocks.workspace.mockImplementation(async (query) => {
    if (query.date_from > query.date_to)
      throw new ApiError(422, "结束日期不能早于开始日期");
    return { items: [{ incomplete_metrics: [] }] };
  });
  render(
    <AppProviders>
      <OutputDetail projectId={12} navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByText("张三");
  fireEvent.change(screen.getByLabelText("产出开始日期"), {
    target: { value: "2026-10-01" },
  });
  await waitFor(() => expect(mocks.workspace).toHaveBeenCalledTimes(2));
  fireEvent.change(screen.getByLabelText("产出结束日期"), {
    target: { value: "2026-10-07" },
  });
  await waitFor(() => expect(mocks.workspace).toHaveBeenCalledTimes(3));
  await screen.findByText("张三");
  fireEvent.change(screen.getByLabelText("产出开始日期"), {
    target: { value: "2026-10-10" },
  });
  expect(await screen.findByText("结束日期不能早于开始日期")).toBeVisible();
  expect(screen.getByLabelText("产出结束日期")).toHaveValue("2026-10-07");
  expect(mocks.workspace).toHaveBeenCalledTimes(3);
  fireEvent.change(screen.getByLabelText("产出结束日期"), {
    target: { value: "2026-10-12" },
  });
  await screen.findByText("张三");
  expect(
    screen.queryByText("结束日期不能早于开始日期"),
  ).not.toBeInTheDocument();
  expect(mocks.workspace).toHaveBeenLastCalledWith(
    expect.objectContaining({ date_from: "2026-10-10", date_to: "2026-10-12" }),
    expect.any(AbortSignal),
  );
});

it.each([401, 403, 404])(
  "clears protected detail and editable dates on permission refresh denial %s during an invalid draft",
  async (status) => {
    mocks.project.mockResolvedValue({ ...project, can_sync: true });
    render(
      <AppProviders>
        <OutputDetail projectId={12} navigate={vi.fn()} />
      </AppProviders>,
    );
    await screen.findByText("张三");
    fireEvent.change(screen.getByLabelText("产出结束日期"), {
      target: { value: "2026-09-28" },
    });
    mocks.project.mockRejectedValue(new ApiError(status, "无权访问项目"));
    await act(async () => {
      window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT));
    });
    await screen.findByText(status === 401
      ? "登录已失效，请重新登录。完成登录后再打开此页面。"
      : "当前无权访问或记录不存在，已清除页面资料。");

    expect(screen.queryByText("张三")).not.toBeInTheDocument();
    expect(screen.queryByText("P12 · 语音标注")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("产出开始日期")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "同步产出" }),
    ).not.toBeInTheDocument();
  },
);

it("persists active tab and filters across drill-down return and respects return origin", async () => {
  const navigate = vi.fn();
  const view = render(
    <AppProviders>
      <PilotNavigationProvider path="/project-people" userId={7}>
        <div>People</div>
      </PilotNavigationProvider>
    </AppProviders>,
  );
  view.rerender(
    <AppProviders>
      <PilotNavigationProvider path="/outputs/projects/12" userId={7}>
        <OutputDetail projectId={12} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("张三");
  expect(screen.getByRole("button", { name: "返回在项人员" })).toBeVisible();

  fireEvent.change(screen.getByLabelText("工作类型筛选"), { target: { value: "质检" } });
  await waitFor(() =>
    expect(mocks.records).toHaveBeenLastCalledWith(
      12,
      expect.objectContaining({ work_type: "质检" }),
      expect.any(AbortSignal),
    ),
  );
  fireEvent.click(screen.getByRole("tab", { name: "同步任务" }));
  expect(screen.getByRole("tab", { name: "同步任务" })).toHaveAttribute("aria-selected", "true");

  // Drill into job detail and return to OutputDetail.
  view.rerender(
    <AppProviders>
      <PilotNavigationProvider path="/outputs/jobs/3" userId={7}>
        <div>Job</div>
      </PilotNavigationProvider>
    </AppProviders>,
  );
  view.rerender(
    <AppProviders>
      <PilotNavigationProvider path="/outputs/projects/12" userId={7}>
        <OutputDetail projectId={12} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await waitFor(() =>
    expect(screen.getByRole("tab", { name: "同步任务" })).toHaveAttribute("aria-selected", "true"),
  );
  fireEvent.click(screen.getByRole("tab", { name: "产出记录" }));
  expect(screen.getByLabelText("工作类型筛选")).toHaveValue("质检");
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  expect(screen.getByLabelText("工作类型筛选")).toHaveValue("");
  fireEvent.click(screen.getByRole("button", { name: "返回在项人员" }));
  expect(navigate).toHaveBeenCalledWith("/project-people");
});
