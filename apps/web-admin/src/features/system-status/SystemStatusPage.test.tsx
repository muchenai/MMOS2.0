import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { legacyCapabilities } from "../../test/fixtures";
import { ApiError, type Capabilities, type Schema } from "../projects/api";
import { SystemStatusPage } from "./SystemStatusPage";
import { AppRoutes } from "../../app/AppRoutes";
import { Suspense } from "react";

const { load } = vi.hoisted(() => ({ load: vi.fn() }));
vi.mock("./api", () => ({ runtimeStatus: load }));
const revision = "a".repeat(40);
const data: Schema["SystemRuntimeStatus"] = {
  checked_at: "2026-11-06T06:00:00Z", backend_revision: revision, config_version: "v1",
  consistency: "match", consistency_reasons: [],
  components: [
    { key: "web", label: "Web", state: "ready", revision, config_version: "v1", observed_at: "2026-11-06T06:00:00Z", reason_code: null },
    { key: "project_worker", label: "项目 Worker", state: "unknown", revision: null, config_version: null, observed_at: null, reason_code: "heartbeat_missing" },
    { key: "hr_tasks", label: "HR 任务", state: "not_integrated", revision: null, config_version: null, observed_at: null, reason_code: "signal_not_integrated" },
  ],
  jobs: [{ key: "output", label: "产出同步", state: "unknown", observed_at: null, queued: null, running: null, failed: null, last_success_at: null, last_failure_at: null, issues: [] }],
};
const capabilities = { ...legacyCapabilities, operations: { "iam.view_system_status": true } };
function page(caps: Capabilities = capabilities) { return render(<SystemStatusPage capabilities={caps} />); }
it("identifies synthetic readiness without claiming business execution or granting business links", async () => {
  load.mockResolvedValue({ ...data, components: [{ ...data.components[2], label: "HR 任务（本地模拟）", state: "ready", reason_code: "local_simulation_ready" }], jobs: [{ ...data.jobs[0], label: "产出同步（备份记录，模拟任务不消费）" }] });
  page();
  const row = (await screen.findByText("HR 任务（本地模拟）")).closest("tr")!;
  expect(within(row).getByText("就绪")).toBeVisible();
  expect(within(row).getByText("本地模拟心跳与任务结果")).toBeVisible();
  expect(within(row).getByText("合成任务已执行，不消费真实业务任务")).toBeVisible();
  expect(screen.getByText("产出同步（备份记录，模拟任务不消费）")).toBeVisible();
  expect(screen.queryByRole("link", { name: "查看产出收集" })).not.toBeInTheDocument();
});
beforeEach(() => {
  load.mockReset(); load.mockResolvedValue(data);
  vi.stubGlobal("__MMOS_BUILD__", { revision, builtAt: "2026-11-06T05:00:00Z" });
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });
it("denies a direct route without explicit runtime permission even with audit access", () => {
  render(<Suspense><AppRoutes path="/system-status" user={{ id: 1, display_name: "员工", employee_no: "E1", permissions: [] }} capabilities={{ ...capabilities, operations: {} }} capabilitiesFailed={false} canReadAudit navigate={vi.fn()} /></Suspense>);
  expect(screen.queryByRole("heading", { name: "运行状态" })).not.toBeInTheDocument();
  expect(load).not.toHaveBeenCalled();
});
it("shows scoped observations and never promotes a missing signal to ready or null counts to zero", async () => {
  page();
  expect(await screen.findByRole("heading", { name: "运行状态" })).toBeVisible();
  await screen.findByText("HR 任务");
  expect(screen.getByText("未接入")).toBeVisible();
  const worker = screen.getByText("项目 Worker").closest("tr")!;
  expect(screen.getByText("项目 Worker 版本")).toBeVisible();
  expect(screen.queryByText("项目 Worker版本")).not.toBeInTheDocument();
  expect(within(worker).getByText("未知")).toBeVisible();
  expect(within(worker).getByText("未收到心跳")).toBeVisible();
  expect(screen.getByText("近24小时失败")).toBeVisible();
  expect(screen.queryByRole("button", { name: "重启服务" })).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "查看产出收集" })).not.toBeInTheDocument();
  expect(within(screen.getByText("产出同步").closest("tr")!).queryByText("0")).not.toBeInTheDocument();
});
it("explains missing heartbeat and release evidence once per component", async () => {
  const worker = data.components[1];
  load.mockResolvedValue({
    ...data, config_version: null, consistency: "unknown",
    consistency_reasons: ["web_metadata_missing", "project_worker_unavailable", "project_worker_metadata_missing",
      "project_beat_unknown", "project_beat_metadata_missing"],
    components: [
      { ...data.components[0], config_version: null },
      worker,
      { ...worker, key: "project_beat", label: "项目 Beat" },
    ],
  });
  page();
  expect(await screen.findByText("Web 缺少配置版本、项目 Worker 未收到心跳、项目 Beat 未收到心跳")).toBeVisible();
  expect(screen.queryByText(/观测未核实/)).not.toBeInTheDocument();
  expect(screen.queryByText("版本与配置一致")).not.toBeInTheDocument();
});

it("warns when the loaded browser build differs from the backend", async () => {
  vi.stubGlobal("__MMOS_BUILD__", { revision: "b".repeat(40), builtAt: "2026-11-06T05:00:00Z" });
  page(); expect(await screen.findByText(/版本不一致，请刷新页面并检查部署/)).toBeVisible();
});
it("keeps dirty revisions unverified", async () => {
  vi.stubGlobal("__MMOS_BUILD__", { revision: revision + "-dirty", builtAt: "2026-11-06T05:00:00Z" });
  page(); expect(await screen.findByText(/版本未核实/)).toBeVisible();
});
it.each([401, 403])("erases previous observations after API %s", async status => {
  page(); await screen.findByText("HR 任务");
  load.mockRejectedValueOnce(new ApiError(status, undefined));
  fireEvent.click(screen.getByRole("button", { name: "刷新" }));
  await waitFor(() => expect(screen.queryByText("HR 任务")).not.toBeInTheDocument());
});
it("retains observations with an explicit stale label on a network error", async () => {
  page(); await screen.findByText("HR 任务"); load.mockRejectedValueOnce(new TypeError("network"));
  fireEvent.click(screen.getByRole("button", { name: "刷新" }));
  expect(await screen.findByText("刷新失败，数据已过期，请重试")).toBeVisible(); expect(screen.getByText("HR 任务")).toBeVisible();
});
it("links business sections only with their existing permission", async () => {
  const navigate = vi.fn();
  render(<SystemStatusPage capabilities={{ ...capabilities, permissions_mode: "GRANULAR", operations: { ...capabilities.operations, "annotation.view_project_output": true } }} navigate={navigate} />);
  const outputLink = await screen.findByRole("link", { name: "查看产出收集" });
  expect(outputLink).toHaveAttribute("href", "/outputs");
  fireEvent.click(outputLink);
  expect(navigate).toHaveBeenCalledWith("/outputs");
  expect(screen.queryByRole("link", { name: "查看出勤提报" })).not.toBeInTheDocument();
});

it("links attendance shortcut to the combined /output-attendance?section=attendance route", async () => {
  const navigate = vi.fn();
  render(<SystemStatusPage capabilities={{ ...capabilities, permissions_mode: "GRANULAR", operations: { ...capabilities.operations, "annotation.view_monthly_attendance": true } }} navigate={navigate} />);
  const attendanceLink = await screen.findByRole("link", { name: "查看出勤提报" });
  expect(attendanceLink).toHaveAttribute("href", "/output-attendance?section=attendance");
  fireEvent.click(attendanceLink);
  expect(navigate).toHaveBeenCalledWith("/output-attendance?section=attendance");
});
it("polls visible documents every 30 seconds without overlapping and aborts on unmount", async () => {
  vi.useFakeTimers();
  const view = page(); await act(async () => { await Promise.resolve(); });
  expect(screen.getByText("HR 任务")).toBeVisible();
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
  await act(async () => { await vi.advanceTimersByTimeAsync(60_000); }); expect(load).toHaveBeenCalledTimes(1);
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  let finish!: (value: Schema["SystemRuntimeStatus"]) => void;
  load.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
  const signal = load.mock.calls.at(-1)![0] as AbortSignal;
  await act(async () => { await vi.advanceTimersByTimeAsync(60_000); }); expect(load).toHaveBeenCalledTimes(2);
  view.unmount(); expect(signal.aborted).toBe(true);
  await act(async () => { finish(data); });
});
