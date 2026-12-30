import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import {
  EMPTY_CAPABILITIES,
  PERMISSIONS_CHANGED_EVENT,
} from "../projects/permissions";
import { ApiError } from "../projects/api";
import { outputJobFixture } from "../../test/outputFixtures";
import OutputPage from "./OutputPage";
const mocks = vi.hoisted(() => ({
  workspace: vi.fn(),
  config: vi.fn(),
  save: vi.fn(),
  sync: vi.fn(),
}));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  outputApi: mocks,
}));
const row = {
  project_id: 12,
  project_code: "P12",
  project_name: "语音标注",
  customer_name: "客户甲",
  pm_name: "王PM",
  can_view_source: true,
  can_edit_source: true,
  can_view_output: true,
  can_sync_permission: true,
  can_sync: false,
  can_bypass_backfill: false,
  source_status: "UNCONFIGURED",
  source_version: 0,
  logical_source_id: "",
  sync_ready: false,
  sync_status: "NOT_CONNECTED",
  latest_job: null,
  last_successful_collection_at: null,
  person_entry_count: 0,
  pending_quantity: null,
  incomplete_metrics: ["output_quantity"],
  summary: { totals: { output_quantity: "9", effective_quantity: "0" } },
};
const config = {
  project_id: 12,
  version: 0,
  kind: "FEISHU",
  table_url: "",
  can_edit: true,
  status: "UNCONFIGURED",
  missing_columns: [],
  present_columns: [],
  field_mapping: {},
};
const capabilities = {
  ...EMPTY_CAPABILITIES,
  operations: {
    "annotation.view_project_output_configuration": true,
    "annotation.manage_project_output_configuration": true,
    "annotation.view_project_output": true,
    "annotation.sync_project_output": true,
  },
};
beforeEach(() => {
  sessionStorage.clear();
  vi.clearAllMocks();
  mocks.workspace.mockResolvedValue({
    count: 21,
    items: [row],
    today: "2026-10-15",
    date_from: "2026-10-15",
    date_to: "2026-10-15",
    recent_date_from: "2026-10-01",
  });
  mocks.config.mockResolvedValue(config);
});
it("opens output details from row cells or Enter while keeping row actions independent", async () => {
  const navigate = vi.fn();
  render(<AppProviders><OutputPage capabilities={capabilities} navigate={navigate} /></AppProviders>);
  const name = await screen.findByText(row.project_name);
  const tableRow = name.closest("tr")!;
  fireEvent.click(screen.getByText(row.project_code));
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/outputs/projects/12");
  navigate.mockClear();
  fireEvent.keyDown(tableRow, { key: "Enter" });
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/outputs/projects/12");
  navigate.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "查看产出" }));
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/outputs/projects/12");
  navigate.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "同步产出" }));
  expect(navigate).not.toHaveBeenCalled();
  expect(mocks.sync).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "配置产出表" }));
  await screen.findByLabelText("飞书产出表格链接");
  expect(navigate).not.toHaveBeenCalled();
});

it("uses a synchronized header above the horizontally scrollable output rows", async () => {
  render(<AppProviders><OutputPage capabilities={capabilities} /></AppProviders>);
  const heading = await screen.findByRole("columnheader", { name: "项目名称" });
  const table = heading.closest(".oa-scroll-table")!;
  expect(heading.closest(".ant-table-sticky-holder")).toBeInTheDocument();
  expect(table.querySelector(".ant-table-body")).toContainElement(screen.getByText(row.project_name));
});

it.each(["function", "object"])("does not enable row navigation without %s output access", async (missing) => {
  const navigate = vi.fn();
  mocks.workspace.mockResolvedValue({ count: 1, items: [{ ...row, can_view_output: missing !== "object" }] });
  render(<AppProviders><OutputPage capabilities={{ ...capabilities, operations: { ...capabilities.operations, "annotation.view_project_output": missing !== "function" } }} navigate={navigate} /></AppProviders>);
  const name = await screen.findByText(row.project_name);
  const tableRow = name.closest("tr")!;
  fireEvent.click(name);
  fireEvent.click(screen.getByText(row.project_code));
  fireEvent.keyDown(tableRow, { key: "Enter" });
  expect(tableRow).not.toHaveAttribute("tabindex");
  expect(navigate).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "查看产出" })).not.toBeInTheDocument();
});

it("shows long project names as plain text with hover access and a direct copy action", async () => {
  const name = "Eval&Insight-RL task生产项目-包人月-202608028-".repeat(8);
  mocks.workspace.mockResolvedValue({ count: 1, items: [{ ...row, project_name: name }] });
  render(<AppProviders><OutputPage capabilities={capabilities} /></AppProviders>);
  expect(await screen.findByText(name)).toBeVisible();
  fireEvent.mouseOver(screen.getByText(name));
  expect(await screen.findByRole("tooltip")).toHaveTextContent(name);
  expect(screen.getByRole("button", { name: "复制项目名称" })).toBeVisible();
  expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
});

it("unifies unconfigured projects and preserves zero while hiding incomplete totals", async () => {
  render(
    <AppProviders>
      <OutputPage capabilities={capabilities} />
    </AppProviders>,
  );
  await screen.findByText("语音标注");
  expect(
    screen.queryByRole("tab", { name: "来源配置" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByText("9")).not.toBeInTheDocument();
  expect(screen.getAllByText("0").length).toBeGreaterThan(0);
  fireEvent.click(screen.getByRole("button", { name: "配置产出表" }));
  await screen.findByLabelText("飞书产出表格链接");
  expect(mocks.config).toHaveBeenCalledWith(12, expect.any(AbortSignal));
});
it("searches, paginates and clears source modal on permission change", async () => {
  render(
    <AppProviders>
      <OutputPage capabilities={capabilities} />
    </AppProviders>,
  );
  await screen.findByText("语音标注");
  fireEvent.change(screen.getByLabelText("产出项目搜索"), {
    target: { value: "语音" },
  });
  fireEvent.keyDown(screen.getByLabelText("产出项目搜索"), {
    key: "Enter",
    code: "Enter",
  });
  await waitFor(() =>
    expect(mocks.workspace).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: "语音", offset: 0, limit: 20 }),
      expect.any(AbortSignal),
    ),
  );
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() =>
    expect(mocks.workspace).toHaveBeenLastCalledWith(
      expect.objectContaining({ offset: 20 }),
      expect.any(AbortSignal),
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "配置产出表" }));
  await screen.findByLabelText("飞书产出表格链接");
  await act(async () =>
    window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)),
  );
  expect(screen.queryByLabelText("飞书产出表格链接")).not.toBeInTheDocument();
});
it("requires function permission as well as object authority and ignores late protected responses", async () => {
  let resolve!: (value: unknown) => void;
  mocks.config.mockImplementation(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const view = render(
    <AppProviders>
      <OutputPage capabilities={capabilities} />
    </AppProviders>,
  );
  await screen.findByText("语音标注");
  fireEvent.click(screen.getByRole("button", { name: "配置产出表" }));
  await waitFor(() => expect(mocks.config).toHaveBeenCalled());
  await act(async () =>
    window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)),
  );
  await act(async () => resolve(config));
  expect(screen.queryByLabelText("飞书产出表格链接")).not.toBeInTheDocument();
  view.unmount();
  render(
    <AppProviders>
      <OutputPage
        capabilities={{
          ...EMPTY_CAPABILITIES,
          operations: { "annotation.view_project_output": true },
        }}
      />
    </AppProviders>,
  );
  await screen.findByText("语音标注");
  expect(
    screen.queryByRole("button", { name: "配置产出表" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "同步产出" }),
  ).not.toBeInTheDocument();
});
it("renders actionable empty and failed loads", async () => {
  mocks.workspace.mockResolvedValueOnce({ count: 0, items: [] });
  const view = render(
    <AppProviders>
      <OutputPage capabilities={capabilities} />
    </AppProviders>,
  );
  await screen.findByText("暂无可访问项目，请确认项目分工及产出权限。");
  view.unmount();
  mocks.workspace.mockRejectedValue(new Error("项目列表读取失败"));
  render(
    <AppProviders>
      <OutputPage capabilities={capabilities} />
    </AppProviders>,
  );
  await screen.findByText("项目列表读取失败");
});

it("accepts a row sync for selected dates without claiming task success or auto starting", async () => {
  mocks.workspace.mockResolvedValue({
    count: 1,
    items: [
      {
        ...row,
        can_sync: true,
        source_status: "CONFIGURED",
        source_version: 3,
      },
    ],
    today: "2026-10-15",
    date_from: "2026-10-15",
    date_to: "2026-10-15",
    recent_date_from: "2026-10-01",
  });
  mocks.sync.mockResolvedValue({ ...outputJobFixture, status: "QUEUED" });
  render(
    <AppProviders>
      <OutputPage capabilities={capabilities} />
    </AppProviders>,
  );
  await screen.findByText("语音标注");
  expect(mocks.sync).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "同步产出" }));
  expect(await screen.findByLabelText("开始日期")).toHaveValue("2026-10-15");
  fireEvent.click(screen.getByRole("button", { name: "开始同步" }));
  await screen.findByText("同步任务已受理，完成后更新统计");
  expect(mocks.sync).toHaveBeenCalledWith(
    12,
    expect.objectContaining({
      version: 3,
      date_from: "2026-10-15",
      date_to: "2026-10-15",
    }),
  );
});

it("filters the unified workspace by selected project identity", async () => {
  render(
    <AppProviders>
      <OutputPage capabilities={capabilities} />
    </AppProviders>,
  );
  await screen.findByText("语音标注");
  fireEvent.mouseDown(screen.getByLabelText("产出项目筛选"));
  fireEvent.click(
    await screen.findByText("P12 · 语音标注", {
      selector: ".ant-select-item-option-content",
    }),
  );
  await waitFor(() =>
    expect(mocks.workspace).toHaveBeenLastCalledWith(
      expect.objectContaining({ project_id: 12, offset: 0 }),
      expect.any(AbortSignal),
    ),
  );
});

it.each(["draft", "pending", "denied"])(
  "preserves another project's %s sync form through running-job polls",
  async (mode) => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    let resolvePoll!: (value: unknown) => void;
    let rejectPoll!: (error: Error) => void;
    let resolveSync!: (value: unknown) => void;
    const page = {
      count: 2,
      today: "2026-10-15",
      date_from: "2026-10-15",
      date_to: "2026-10-15",
      recent_date_from: "2026-10-01",
      items: [
        {
          ...row,
          project_id: 11,
          project_code: "P11",
          project_name: "运行项目A",
          sync_status: "RUNNING",
          latest_job: { ...outputJobFixture, status: "RUNNING" },
          can_sync: false,
        },
        {
          ...row,
          project_id: 12,
          project_name: "可同步项目B",
          source_status: "CONFIGURED",
          source_version: 5,
          can_sync: true,
        },
      ],
    };
    mocks.workspace
      .mockResolvedValue(page)
      .mockImplementationOnce(async () => page)
      .mockImplementationOnce(async () => page)
      .mockImplementationOnce(
        () =>
          new Promise((done, reject) => {
            resolvePoll = done;
            rejectPoll = reject;
          }),
      );
    mocks.sync.mockImplementation(
      () =>
        new Promise((done) => {
          resolveSync = done;
        }),
    );
    const view = render(
      <AppProviders>
        <OutputPage capabilities={capabilities} />
      </AppProviders>,
    );
    try {
      await act(async () => {});
      fireEvent.click(screen.getAllByRole("button", { name: "同步产出" })[1]);
      const reason = screen.getByLabelText("同步说明");
      fireEvent.change(reason, { target: { value: "B的同步说明" } });
      fireEvent.change(screen.getByLabelText("开始日期"), {
        target: { value: "2026-10-12" },
      });
      if (mode !== "draft") {
        fireEvent.click(screen.getByRole("button", { name: "开始同步" }));
        await act(async () => {});
        expect(mocks.sync).toHaveBeenCalledTimes(1);
      }
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000);
      });
      expect(mocks.workspace).toHaveBeenCalledTimes(3);
      expect(screen.getByText("运行项目A")).toBeInTheDocument();
      expect(screen.getByLabelText("同步说明")).toBe(reason);
      expect(reason).toHaveValue("B的同步说明");
      if (mode === "denied") {
        await act(async () => rejectPoll(new ApiError(403, "产出权限已撤销")));
        expect(screen.queryByLabelText("同步说明")).not.toBeInTheDocument();
        await act(async () =>
          resolveSync({ ...outputJobFixture, status: "QUEUED" }),
        );
        expect(
          screen.queryByText("同步任务已受理，完成后更新统计"),
        ).not.toBeInTheDocument();
        return;
      }
      await act(async () =>
        resolvePoll({
          ...page,
          items: page.items.map((item) => ({ ...item, source_version: 6 })),
        }),
      );
      expect(screen.getByLabelText("开始日期")).toHaveValue("2026-10-12");
      expect(screen.getByLabelText("同步说明")).toBe(reason);
      if (mode === "draft") {
        fireEvent.click(screen.getByRole("button", { name: "开始同步" }));
        await act(async () => {});
      }
      expect(mocks.sync).toHaveBeenCalledWith(
        12,
        expect.objectContaining({
          version: 5,
          reason: "B的同步说明",
          date_from: "2026-10-12",
          date_to: "2026-10-15",
        }),
      );
      await act(async () =>
        resolveSync({ ...outputJobFixture, status: "QUEUED" }),
      );
      await act(async () => {
        await vi.advanceTimersByTimeAsync(500);
      });
      // Message CSS motion is independent of this fake clock; presence proves acceptance feedback.
      expect(
        screen.getByText("同步任务已受理，完成后更新统计"),
      ).toBeInTheDocument();
      expect(screen.queryByLabelText("同步说明")).not.toBeInTheDocument();
      expect(mocks.sync).toHaveBeenCalledTimes(1);
    } finally {
      view.unmount();
      vi.useRealTimers();
    }
  },
);
it("deduplicates runtime health warnings and clears them when the server stops authorizing health", async () => {
  mocks.workspace.mockResolvedValue({ count: 1, items: [row], runtime_health: { checked_at: "2026-11-04T08:00:00Z", issues: [{ code: "worker_unavailable", count: 1 }, { code: "worker_unavailable", count: 1 }, { code: "project_app_not_configured", count: 2 }] } });
  render(<AppProviders><OutputPage capabilities={capabilities} /></AppProviders>);
  expect(await screen.findByText("产出同步运行异常")).toBeVisible();
  expect(screen.getByText(/同步执行服务不可用/).textContent?.match(/同步执行服务不可用/g)).toHaveLength(1);
  expect(screen.getByText(/项目飞书应用未配置/)).toBeVisible();
  mocks.workspace.mockResolvedValue({ count: 1, items: [row], runtime_health: null });
  fireEvent.click(screen.getByRole("button", { name: /刷\s*新/ }));
  await waitFor(() => expect(screen.queryByText("产出同步运行异常")).not.toBeInTheDocument());
});

it("opens the exact failed task from authorized runtime source details", async () => {
  const navigate = vi.fn();
  mocks.workspace.mockResolvedValue({
    count: 1, items: [row],
    runtime_health: {
      checked_at: "2026-11-05T03:11:00Z",
      issues: [{ code: "repeated_source_failure", count: 1 }],
      source_failure_count: 1,
      source_failures: [{
        job_id: 337, project_id: 254, project_code: "C0015", project_name: "测试项目",
        error_code: "project_name_not_found", error_message: "未找到项目名称与当前项目一致的记录",
      }],
    },
  });
  render(<AppProviders><OutputPage capabilities={capabilities} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByText("查看受影响项目（1）"));
  expect(screen.getByText("未找到项目名称与当前项目一致的记录")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看失败任务 #337" }));
  expect(navigate).toHaveBeenCalledWith("/outputs/jobs/337");
});

it("restores workspace search and pagination when the list remounts after detail", async () => {
  mocks.workspace.mockResolvedValue({ count: 45, items: [row] });
  const page = (path: string) => <AppProviders><PilotNavigationProvider path={path}>{path === "/outputs" ? <OutputPage capabilities={capabilities} /> : <div>Output detail</div>}</PilotNavigationProvider></AppProviders>;
  const view = render(page("/outputs"));
  await screen.findByText("语音标注");
  fireEvent.change(screen.getByPlaceholderText("搜索项目编号、名称或 PM"), { target: { value: "语音" } });
  fireEvent.keyDown(screen.getByPlaceholderText("搜索项目编号、名称或 PM"), { key: "Enter", code: "Enter", keyCode: 13 });
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(mocks.workspace).toHaveBeenCalledWith(expect.objectContaining({ search: "语音", offset: 20 }), expect.any(AbortSignal)));
  view.rerender(page("/outputs/projects/12"));
  view.rerender(page("/outputs"));
  expect(screen.getByPlaceholderText("搜索项目编号、名称或 PM")).toHaveValue("语音");
  await waitFor(() => expect(mocks.workspace).toHaveBeenCalledWith(expect.objectContaining({ search: "语音", offset: 20 }), expect.any(AbortSignal)));
});

it("searches project options independently of the workspace filters", async () => {
  render(<AppProviders><OutputPage capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText(row.project_name);
  const selector = screen.getByRole("combobox", { name: "产出项目筛选" });
  fireEvent.change(selector, { target: { value: "P99" } });
  await waitFor(() => expect(mocks.workspace).toHaveBeenCalledWith({ search: "P99", offset: 0, limit: 20 }, expect.any(AbortSignal)));
});

it("ignores older option searches and clears options on permission revocation", async () => {
  const page = { count: 1, items: [row] };
  let finishOld!: (value: unknown) => void;
  let finishNew!: (value: unknown) => void;
  mocks.workspace.mockImplementation((query) => query.search === "old" ? new Promise(done => { finishOld = done; }) : query.search === "new" ? new Promise(done => { finishNew = done; }) : Promise.resolve(page));
  render(<AppProviders><OutputPage capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText(row.project_name);
  const selector = screen.getByRole("combobox", { name: "产出项目筛选" });
  fireEvent.change(selector, { target: { value: "old" } });
  await waitFor(() => expect(finishOld).toBeTypeOf("function"));
  expect(screen.queryByText(`${row.project_code} · ${row.project_name}`)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "下一页" })).toBeDisabled();
  fireEvent.change(selector, { target: { value: "new" } });
  await waitFor(() => expect(finishNew).toBeTypeOf("function"));
  await act(async () => finishNew({ count: 1, items: [{ ...row, project_id: 99, project_code: "P99", project_name: "new-result" }] }));
  expect(await screen.findByText("P99 · new-result")).toBeInTheDocument();
  await act(async () => finishOld({ count: 1, items: [{ ...row, project_id: 98, project_code: "P98", project_name: "old-result" }] }));
  expect(screen.queryByText("P98 · old-result")).not.toBeInTheDocument();
  mocks.workspace.mockRejectedValue(new ApiError(403, "denied"));
  await act(async () => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  await waitFor(() => expect(screen.queryByText("P99 · new-result")).not.toBeInTheDocument());
});

it("persists selected project option label across remount and clears all filters", async () => {
  const renderPage = () => (
    <AppProviders>
      <PilotNavigationProvider path="/outputs" userId={7}>
        <OutputPage capabilities={capabilities} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>
  );
  const view = render(renderPage());
  await screen.findByText("语音标注");
  fireEvent.mouseDown(screen.getByLabelText("产出项目筛选"));
  fireEvent.click(
    await screen.findByText("P12 · 语音标注", {
      selector: ".ant-select-item-option-content",
    }),
  );
  await waitFor(() =>
    expect(mocks.workspace).toHaveBeenLastCalledWith(
      expect.objectContaining({ project_id: 12, offset: 0 }),
      expect.any(AbortSignal),
    ),
  );
  view.unmount();

  // Remount with empty workspace option page — persisted selectedOption keeps label intact.
  mocks.workspace.mockResolvedValue({ count: 0, items: [] });
  render(renderPage());
  expect(await screen.findByText("P12 · 语音标注")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() =>
    expect(mocks.workspace).toHaveBeenLastCalledWith(
      expect.objectContaining({ project_id: undefined, search: "", source_status: "", sync_status: "", offset: 0 }),
      expect.any(AbortSignal),
    ),
  );
});

it("renders workspace rows, filter options and binding picker in exact backend newest-first order", async () => {
  const newestItems = [
    { ...row, project_id: 120, project_code: "C0015202612050002", project_name: "十二月最新项目" },
    { ...row, project_id: 118, project_code: "C0015202611150001", project_name: "十一月项目" },
    { ...row, project_id: 57, project_code: "C0015202610270001", project_name: "十月旧项目" },
  ];
  mocks.workspace.mockResolvedValue({
    count: newestItems.length,
    items: newestItems,
    today: "2026-12-10",
    date_from: "2026-12-10",
    date_to: "2026-12-10",
    recent_date_from: "2026-11-26",
  });
  const { container } = render(
    <AppProviders>
      <OutputPage capabilities={capabilities} />
    </AppProviders>,
  );
  await screen.findByText("十二月最新项目");
  const renderedKeys = Array.from(
    container.querySelectorAll(".oa-scroll-table tbody tr[data-row-key]"),
  ).map((tr) => tr.getAttribute("data-row-key"));
  expect(renderedKeys).toEqual(["120", "118", "57"]);

  fireEvent.mouseDown(screen.getByLabelText("产出项目筛选"));
  await screen.findByText("C0015202612050002 · 十二月最新项目", {
    selector: ".ant-select-item-option-content",
  });
  const optionLabels = Array.from(
    document.querySelectorAll(".ant-select-item-option-content"),
  ).map((el) => el.textContent);
  expect(optionLabels).toEqual([
    "C0015202612050002 · 十二月最新项目",
    "C0015202611150001 · 十一月项目",
    "C0015202610270001 · 十月旧项目",
  ]);

  fireEvent.click(screen.getByRole("button", { name: "绑定产出表" }));
  const pickerInput = await screen.findByLabelText("搜索绑定项目");
  const modal = pickerInput.closest("[role='dialog']") ?? await screen.findByRole("dialog");
  await waitFor(() => {
    const pickerKeys = Array.from(
      modal.querySelectorAll("tbody tr[data-row-key]"),
    ).map((tr) => tr.getAttribute("data-row-key"));
    expect(pickerKeys).toEqual(["120", "118", "57"]);
  });
});

it("keeps all four output action buttons on a single non-wrapping row with widened action column (UI-C07)", async () => {
  const { readFileSync } = await import("node:fs");
  const { resolve } = await import("node:path");
  const css = readFileSync(resolve(import.meta.dirname, "../output-attendance/workspace.css"), "utf8");
  expect(css).toMatch(/\.oa-row-actions\s*\{[^}]*white-space:\s*nowrap/);

  mocks.workspace.mockResolvedValue({
    count: 1,
    items: [
      {
        ...row,
        source_status: "CONFIGURED",
        can_sync: true,
        latest_job: outputJobFixture,
      },
    ],
    today: "2026-10-15",
    date_from: "2026-10-15",
    date_to: "2026-10-15",
    recent_date_from: "2026-10-01",
  });
  const { container } = render(
    <AppProviders>
      <OutputPage capabilities={capabilities} navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByRole("button", { name: "修改产出表" });
  const actionBox = container.querySelector(".oa-row-actions") as HTMLElement;
  expect(actionBox).not.toBeNull();
  expect(actionBox.style.flexWrap).not.toBe("wrap");
  for (const label of ["修改产出表", "同步产出", "查看产出", "查看任务"]) {
    expect(actionBox).toContainElement(screen.getByRole("button", { name: label }));
  }
  const cols = Array.from(container.querySelectorAll("colgroup col"));
  expect(cols.some(col => (col as HTMLElement).style.width === "348px")).toBe(true);
});
