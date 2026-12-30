import { ConfigProvider } from "antd";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi, beforeEach } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { OutingApprovalPage } from "./OutingApprovalPage";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import type { Schema } from "../projects/api";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const testRecord = {
  id: 17, source: "LOCAL_TEST", applicant: "测试申请人", status: "LOCAL_RECORDED", can_retry: false, can_rematch: false,
  feishu_status: null, serial_number: null, start_at: "2026-11-19T09:00:00+08:00",
  end_at: "2026-11-19T10:30:00+08:00", duration_hours: "1.5", updated_at: "2026-11-19T10:00:00+08:00",
} satisfies Schema["OutingRecord"];
const page = {
  count: 1, items: [testRecord], local_status: "READY", feishu_configured: false,
  feishu_readiness: "PROFILE_NOT_HR", official_submission_enabled: true,
  observation_enabled: false, feishu_pending_reads: false,
  can_backfill: false, pending_reads: 0, read_failures: 0,
} satisfies Schema["OutingPage"];
const mount = () => render(
  <AppProviders>
    <ConfigProvider theme={{ token: { motion: false } }}>
      <OutingApprovalPage />
    </ConfigProvider>
  </AppProviders>,
);

beforeEach(() => { clearAllPersistedPageStates(); get.mockReset(); post.mockReset(); });

it("labels the local test record and fetches its allowed detail strictly read-only", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/{record_id}") ? {
    ...testRecord, form: { start_at: testRecord.start_at, end_at: testRecord.end_at, duration_hours: "1.5", reason: "测试事由", image_count: 0 },
  } : page));
  mount();
  expect(await screen.findByText("测试 · 本地")).toBeVisible();
  expect(screen.getByText("飞书外出审批读取未配置")).toBeVisible();
  expect(screen.queryByRole("button", { name: /填写外出申请|填写飞书测试单|填写正式外出申请/ })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看详情" }));
  await waitFor(() => expect(screen.getByText("测试事由")).toBeVisible());
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("外出申请详情")).toBeVisible();
  expect(dialog.getByText("1.5 小时")).toBeVisible();
  expect(dialog.getByText("审批人")).toBeVisible();
  expect(dialog.getByText("本地试提交未分配审批人")).toBeVisible();
  expect(dialog.queryByText(/审批中|已通过/)).not.toBeInTheDocument();
});

it("explains when the HR sync config cannot receive approval events", async () => {
  get.mockResolvedValue(ok({
    ...page,
    count: 0,
    items: [],
    feishu_readiness: "SYNC_CONFIG_NOT_READY",
  }));
  mount();

  expect(await screen.findByText("HR 飞书同步配置尚未启用或公司范围待核对。"))
    .toBeVisible();
});

it("clears visible details on permission loss", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/{record_id}") ? {
    ...testRecord, form: { ...testRecord, reason: "只能授权访问的事由", image_count: 0 },
  } : page));
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  await waitFor(() => expect(screen.getByText("只能授权访问的事由")).toBeVisible());
  get.mockResolvedValue({ error: { detail: "权限已回收" }, response: new Response(null, { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(await screen.findByText(/当前无权访问或记录不存在/)).toBeVisible();
  expect(screen.queryByText("只能授权访问的事由")).not.toBeInTheDocument();
});

it("supports search, Feishu status, and read status filter dropdowns", async () => {
  get.mockResolvedValue(ok({ ...page, feishu_configured: true, local_status: "DISABLED" }));
  mount();
  await screen.findByText("测试 · 本地");

  const search = screen.getByRole("searchbox", { name: "搜索外出审批" });
  fireEvent.change(search, { target: { value: "OUT-88" } });
  fireEvent.keyDown(search, { key: "Enter" });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/integrations/feishu/outing-approvals",
    expect.objectContaining({ params: { query: expect.objectContaining({ q: "OUT-88", offset: 0 }) } }),
  ));

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "飞书审批状态" }));
  fireEvent.click(await screen.findByText("已通过"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/integrations/feishu/outing-approvals",
    expect.objectContaining({ params: { query: expect.objectContaining({ feishu_status: "APPROVED", offset: 0 }) } }),
  ));

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "读取状态" }));
  fireEvent.click(await screen.findByText("读取失败", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/integrations/feishu/outing-approvals",
    expect.objectContaining({ params: { query: expect.objectContaining({ status: "FAILED", offset: 0 }) } }),
  ));
});

it("shows a query failure with retry before a true empty result", async () => {
  get.mockResolvedValueOnce({ error: { detail: "读取列表失败" }, response: new Response(null, { status: 503 }) })
    .mockResolvedValue(ok({ ...page, count: 0, items: [], feishu_configured: true, local_status: "DISABLED" }));
  mount();
  expect(await screen.findByText("读取列表失败")).toBeVisible();
  expect(screen.queryByText(/暂无已读取/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /重\s*试/ }));
  expect(await screen.findByText(/暂无已读取/)).toBeVisible();
});

it("explicitly syncs official Feishu records before reloading the list", async () => {
  const configured = { ...page, count: 0, items: [], feishu_configured: true, local_status: "DISABLED" } satisfies Schema["OutingPage"];
  get.mockResolvedValue(ok(configured));
  post.mockResolvedValue(ok({ discovered: 2, created: 2, enriched: 2, failed: 0, read_only: true }));
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "同步近24小时" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/integrations/feishu/outing-approvals/sync", {},
  ));
  await waitFor(() => expect(get.mock.calls.length).toBeGreaterThanOrEqual(2));
});

it("passes occurred_from and occurred_to when filtering outing approvals by date range", async () => {
  const configured = { ...page, count: 0, items: [], feishu_configured: true, local_status: "DISABLED" } satisfies Schema["OutingPage"];
  get.mockResolvedValue(ok(configured));
  mount();
  const startInput = await screen.findByPlaceholderText("外出日期起");
  const endInput = screen.getByPlaceholderText("外出日期止");
  fireEvent.mouseDown(startInput);
  fireEvent.click(startInput);
  await waitFor(() => expect(document.querySelectorAll(".mmos-date-range-popup .ant-picker-date-panel")).toHaveLength(2));
  fireEvent.change(startInput, { target: { value: "2026-12-01" } });
  fireEvent.keyDown(startInput, { key: "Enter", code: "Enter" });
  fireEvent.mouseDown(endInput);
  fireEvent.change(endInput, { target: { value: "2027-01-08" } });
  fireEvent.keyDown(endInput, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/integrations/feishu/outing-approvals",
    expect.objectContaining({
      params: { query: expect.objectContaining({ occurred_from: "2026-12-01", occurred_to: "2027-01-08", offset: 0 }) },
    }),
  ));
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/integrations/feishu/outing-approvals",
    expect.objectContaining({ params: { query: { offset: 0, limit: 20 } } }),
  ));
});

it("persists outing approval filters across unmount and clears on reset", async () => {
  const configured = { ...page, count: 0, items: [], feishu_configured: true, local_status: "DISABLED" } satisfies Schema["OutingPage"];
  get.mockResolvedValue(ok(configured));
  const mountPersisted = () => render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>
        <PilotNavigationProvider path="/hr/outing-approvals" userId={1}>
          <OutingApprovalPage />
        </PilotNavigationProvider>
      </ConfigProvider>
    </AppProviders>,
  );
  const first = mountPersisted();
  const searchBox = await screen.findByLabelText("搜索外出审批");
  fireEvent.change(searchBox, { target: { value: "外出测试" } });
  fireEvent.keyDown(searchBox, { key: "Enter" });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/integrations/feishu/outing-approvals",
    expect.objectContaining({ params: { query: expect.objectContaining({ q: "外出测试" }) } }),
  ));
  first.unmount();

  get.mockClear();
  mountPersisted();
  expect(await screen.findByLabelText("搜索外出审批")).toHaveValue("外出测试");
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/integrations/feishu/outing-approvals",
    expect.objectContaining({ params: { query: expect.objectContaining({ q: "外出测试" }) } }),
  ));
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/integrations/feishu/outing-approvals",
    expect.objectContaining({ params: { query: { offset: 0, limit: 20 } } }),
  ));
});

it("shows backfill modal and live progress banner on outing approvals page", async () => {
  get.mockResolvedValue(ok({
    ...page,
    count: 0,
    items: [],
    feishu_configured: true,
    local_status: "DISABLED",
    history_read_state: "READING",
    history_progress: {
      state: "READING",
      discovered_count: 12,
      completed_count: 5,
      failed_count: 0,
      pending_count: 7,
      start_date: "2026-11-01",
      through_date: "2026-11-30",
    },
    pending_reads: 7,
    can_backfill: true,
  }));
  post.mockResolvedValue(ok({
    job_ids: [55],
    queued_count: 1,
    start_date: "2026-11-01",
    through_date: "2026-11-30",
    approval_types: ["OUTING_REQUEST"],
  }));

  render(<AppProviders><OutingApprovalPage /></AppProviders>);
  expect(await screen.findByText(/正在补读历史审批：已读取 5 \/ 共发现 12 条，剩余 7 条/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "补读历史审批" }));
  fireEvent.click(await screen.findByRole("button", { name: "开始补读" }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/integrations/feishu/approvals/attendance-history/backfill",
      expect.objectContaining({
        body: expect.objectContaining({ approval_types: ["OUTING_REQUEST"] }),
      }),
    ),
  );
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("a slow but successful backfill response survives the next polling tick", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  try {
    const basePage = { ...page, count: 0, items: [], feishu_configured: true, local_status: "DISABLED" };
    let resolveSlow!: (v: ReturnType<typeof ok>) => void;
    const delayed = new Promise<ReturnType<typeof ok>>(resolve => {
      resolveSlow = resolve;
    });
    get
      .mockResolvedValueOnce(ok({ ...basePage, history_read_state: "READING", pending_reads: 7 }))
      .mockReturnValueOnce(delayed)
      .mockImplementation(() => new Promise(() => {}));
    await act(async () => {
      render(
        <AppProviders>
          <OutingApprovalPage />
        </AppProviders>,
      );
    });
    await act(async () => {
      vi.advanceTimersByTime(5000);
    });
    expect(get).toHaveBeenCalledTimes(2);
    const signal = get.mock.calls[1][1].signal;
    expect(signal.aborted).toBe(false);
    await act(async () => {
      vi.advanceTimersByTime(5000);
    });
    await act(async () => {
      resolveSlow(ok({ ...basePage, history_read_state: "COMPLETED", pending_reads: 0 }));
    });
    expect(signal.aborted).toBe(false);
    expect(await screen.findByText(/外出审批同步\/补读已完成/)).toBeInTheDocument();
  } finally {
    vi.useRealTimers();
  }
});
it("no success before the outing refresh result", async () => {
  let fail!: (reason: Error) => void;
  const delayed = new Promise((_, reject) => {
    fail = reject;
  });
  get.mockResolvedValueOnce(ok(page)).mockReturnValueOnce(delayed);
  mount();
  await screen.findByText("测试申请人");
  fireEvent.click(screen.getByRole("button", { name: /^刷\s*新$/ }));
  expect(get).toHaveBeenCalledTimes(2);
  const premature = !!screen.queryByText("外出记录已刷新");
  await act(async () => {
    fail(new Error("模拟读取中断"));
  });
  expect(await screen.findByText("模拟读取中断")).toBeVisible();
  expect(premature).toBe(false);
});
