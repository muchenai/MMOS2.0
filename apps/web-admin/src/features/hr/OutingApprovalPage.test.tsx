import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi, beforeEach } from "vitest";
import { ConfigProvider } from "antd";
import { OutingApprovalPage } from "./OutingApprovalPage";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import type { Schema } from "../projects/api";
import { fillDateInput } from "../../test/dateInput";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const testRecord = {
  id: 17, source: "LOCAL_TEST", applicant: "测试申请人", status: "LOCAL_RECORDED", can_retry: false,
  feishu_status: null, serial_number: null, start_at: "2026-11-19T09:00:00+08:00",
  end_at: "2026-11-19T10:30:00+08:00", duration_hours: "1.5", updated_at: "2026-11-19T10:00:00+08:00",
} satisfies Schema["OutingRecord"];
const page = {
  count: 1, items: [testRecord], local_status: "READY", feishu_configured: false,
  feishu_readiness: "PROFILE_NOT_HR", official_submission_enabled: false,
  observation_enabled: false, feishu_pending_reads: false,
} satisfies Schema["OutingPage"];
const mount = () => render(<ConfigProvider theme={{ token: { motion: false } }}><OutingApprovalPage /></ConfigProvider>);

beforeEach(() => { get.mockReset(); post.mockReset(); });

it("labels the local test record and fetches its allowed detail without a Feishu status", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/{record_id}") ? {
    ...testRecord, form: { start_at: testRecord.start_at, end_at: testRecord.end_at, duration_hours: "1.5", reason: "测试事由", image_count: 0 },
  } : page));
  mount();
  expect(await screen.findByText("测试 · 本地")).toBeVisible();
  expect(screen.getByText("飞书外出审批读取未配置")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看详情" }));
  const dialog = within(await screen.findByRole("dialog", { name: "外出申请详情" }));
  await waitFor(() => expect(dialog.getByText("测试事由")).toBeVisible());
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

it("clears visible details and hides the submission entry on permission loss", async () => {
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
  expect(screen.queryByRole("button", { name: "填写外出申请" })).not.toBeInTheDocument();
});

it("shows the current applicant in preview and retries a failed local submission with the same key", async () => {
  get.mockResolvedValue(ok(page));
  post.mockImplementation(async (path: string) => {
    if (path.endsWith("/preview")) return ok({
      applicant: "已绑定申请人", start_at: testRecord.start_at, end_at: testRecord.end_at,
      duration_hours: "1.5", reason: "本地测试外出", image_count: 0,
    });
    return ok({ id: 18, status: "LOCAL_FAILED", retryable: true });
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "填写外出申请" }));
  const draft = within(screen.getByRole("dialog", { name: "填写外出申请" }));
  fillDateInput(draft.getByLabelText("开始时间（北京时间）"), "2026-11-19 09:00");
  fillDateInput(draft.getByLabelText("结束时间（北京时间）"), "2026-11-19 10:30");
  fireEvent.change(draft.getByLabelText("外出事由"), { target: { value: "本地测试外出" } });
  fireEvent.click(draft.getByRole("button", { name: "下一步，核对申请" }));
  const review = within(await screen.findByRole("dialog", { name: "核对外出申请" }));
  await waitFor(() => expect(review.getByText("已绑定申请人")).toBeVisible());
  expect(post.mock.calls[0][1].body).toMatchObject({
    start_at: "2026-11-19T09:00:00+08:00", end_at: "2026-11-19T10:30:00+08:00",
  });
  expect(post.mock.calls[0][1].body).not.toHaveProperty("open_id");
  fireEvent.click(review.getByRole("button", { name: "确认本地试提交" }));
  expect(await review.findByText("本地试提交失败")).toBeVisible();
  fireEvent.click(review.getByRole("button", { name: "重试本地提交" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(3));
  expect(post.mock.calls[1][1].body).toEqual(post.mock.calls[2][1].body);
});

it("shows the separate Feishu test receipt and refreshes the same external instance", async () => {
  const row = {
    id: 22, state: "ACCEPTED", serial_number: "TEST-0022", instance_code: "instance-test-22",
    feishu_status: "PENDING", approver_seen: true, updated_at: "2026-11-19T10:00:00+08:00",
    can_refresh: true, last_error_code: "",
  } satisfies Schema["OutingTestRequest"];
  let decision = "PENDING";
  get.mockImplementation(async (path: string) => ok(path.endsWith("/test-requests")
    ? { enabled: true, items: [{ ...row, feishu_status: decision }] }
    : page));
  post.mockImplementation(async () => { decision = "REJECTED"; return ok(row); });
  mount();
  const pilot = within(await screen.findByRole("region", { name: "飞书外出测试单" }));
  expect(pilot.getByText("TEST-0022")).toBeVisible();
  expect(pilot.getByText("审批中")).toBeVisible();
  expect(pilot.getByText("飞书已返回指定审批任务")).toBeVisible();
  expect(screen.getByText("测试 · 本地")).toBeVisible();
  fireEvent.click(pilot.getByRole("button", { name: "申请回查" }));
  expect(await pilot.findByText("已驳回")).toBeVisible();
  expect(post).toHaveBeenCalledWith(
    "/api/v1/integrations/feishu/outing-approvals/test-requests/{request_id}/refresh",
    { params: { path: { request_id: 22 } } },
  );
});

it("requires only the approver selected by the live official branch before submission", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/requests")
    ? { enabled: true, items: [] }
    : page));
  post.mockImplementation(async (path: string, input: { body: { approver_numbers: Record<string, string> } }) => {
    if (!path.endsWith("/preview")) return ok({ id: 18, state: "QUEUED" });
    const selected = input.body.approver_numbers["manager-node"] === "MCE0123";
    return ok({ applicant: "已绑定申请人", start_at: testRecord.start_at, end_at: testRecord.end_at,
      duration_hours: "1.5", reason: "外出拜访", image_count: 0,
      nodes: [{ key: "manager-node", name: "直属主管", selected_name: selected ? "已核对同事" : null }],
      preview_token: selected ? "signed-preview" : null });
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "填写正式外出申请" }));
  const draft = within(screen.getByRole("dialog", { name: "填写外出申请" }));
  fillDateInput(draft.getByLabelText("开始时间（北京时间）"), "2026-11-19 09:00");
  fillDateInput(draft.getByLabelText("结束时间（北京时间）"), "2026-11-19 10:30");
  fireEvent.change(draft.getByLabelText("外出事由"), { target: { value: "外出拜访" } });
  fireEvent.click(draft.getByRole("button", { name: "下一步，核对申请" }));
  const review = within(await screen.findByRole("dialog", { name: "核对外出申请" }));
  expect(review.getByRole("button", { name: "提交正式外出申请" })).toBeDisabled();
  fireEvent.change(review.getByLabelText("直属主管审批人工号"), { target: { value: "MCE0123" } });
  fireEvent.click(review.getByRole("button", { name: "核对审批人" }));
  expect(await review.findByText(/已核对同事/)).toBeInTheDocument();
  fireEvent.click(review.getByRole("button", { name: "提交正式外出申请" }));
  await waitFor(() => expect(post).toHaveBeenLastCalledWith(
    "/api/v1/integrations/feishu/outing-approvals/requests",
    { body: expect.objectContaining({ approver_numbers: { "manager-node": "MCE0123" }, preview_token: "signed-preview" }) },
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
  expect(screen.queryByText(/真实飞书提交尚未启用/)).not.toBeInTheDocument();
});

it("explicitly syncs official Feishu records before reloading the list", async () => {
  const configured = { ...page, count: 0, items: [], feishu_configured: true, local_status: "DISABLED" } satisfies Schema["OutingPage"];
  get.mockResolvedValue(ok(configured));
  post.mockResolvedValue(ok({ discovered: 2, created: 2, enriched: 2, failed: 0, read_only: true }));
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "同步飞书记录" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/integrations/feishu/outing-approvals/sync", {},
  ));
  expect(get.mock.calls.length).toBeGreaterThanOrEqual(2);
});
