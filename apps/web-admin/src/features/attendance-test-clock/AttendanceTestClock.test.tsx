import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../projects/api";
import { AttendanceTestClockProvider } from "./AttendanceTestClockProvider";
import { AttendanceTestClockPanel, AttendanceTestClockBanner } from "./AttendanceTestClock";

const api = vi.hoisted(() => ({ get: vi.fn(), set: vi.fn(), reset: vi.fn() }));
vi.mock("./api", () => ({ testClockApi: api }));
const real = { enabled: true, active: false, can_manage: true, real_now: "2026-11-10T02:00:00Z", business_now: "2026-11-10T02:00:00Z", expires_at: null, revision: 0, timezone: "Asia/Shanghai" };
const fixed = { ...real, active: true, business_now: "2026-12-01T00:00:00+08:00", expires_at: "2026-11-10T04:00:00Z", revision: 1 };
function page() { return render(<AttendanceTestClockProvider enabled><AttendanceTestClockPanel /><AttendanceTestClockBanner /></AttendanceTestClockProvider>); }
beforeEach(() => { vi.resetAllMocks(); api.get.mockResolvedValue(real); api.set.mockResolvedValue(fixed); api.reset.mockResolvedValue({ ...real, revision: 2 }); Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" }); });
afterEach(() => vi.useRealTimers());

function setPickerTime(value: string) {
  const input = screen.getByLabelText("固定业务时间（北京时间）");
  fireEvent.mouseDown(input);
  fireEvent.change(input, { target: { value } });
  fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
}

it("requires acknowledgement before changing a shared business database clock", async () => {
  api.get.mockResolvedValue({ ...real, mode: "BUSINESS" });
  api.set.mockResolvedValue({ ...fixed, mode: "BUSINESS" });
  page();
  await screen.findByText("出勤业务时钟");
  expect(screen.getByText(/当前连接业务库/)).toBeVisible();
  setPickerTime("2026-12-01 00:00:00");
  expect(screen.getByRole("button", { name: "启用固定时间" })).toBeDisabled();
  fireEvent.click(screen.getByRole("checkbox", { name: /确认出勤记录/ }));
  fireEvent.click(screen.getByRole("button", { name: "启用固定时间" }));
  await waitFor(() => expect(api.set).toHaveBeenCalledWith({ business_now: "2026-12-01T00:00:00+08:00", duration_minutes: 120, revision: 0, acknowledge_business_data: true }));
  expect(await screen.findByText(/业务时钟生效中/)).toBeVisible();
});

it("hides the disabled feature and never exposes controls to read-only users", async () => {
  api.get.mockResolvedValue({ ...real, enabled: false, can_manage: false });
  const view = page(); await act(async () => {});
  expect(screen.queryByText("出勤测试时钟")).not.toBeInTheDocument();
  view.unmount(); api.get.mockResolvedValue({ ...fixed, can_manage: false }); page();
  expect(await screen.findByText(/测试时钟生效中/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "启用固定时间" })).not.toBeInTheDocument();
});

it("submits explicit Beijing wall time and resets without deleting data", async () => {
  page(); await screen.findByLabelText("固定业务时间（北京时间）");
  expect(screen.getAllByText("2026-11-10 10:00:00")).toHaveLength(2);
  setPickerTime("2026-12-01 00:00:00");
  fireEvent.click(screen.getByRole("button", { name: "启用固定时间" }));
  await waitFor(() => expect(api.set).toHaveBeenCalledWith({ business_now: "2026-12-01T00:00:00+08:00", duration_minutes: 120, revision: 0 }));
  expect(await screen.findByText(/测试时钟生效中/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "恢复真实时间" }));
  expect(await screen.findByText("已恢复真实时间，已有出勤记录保留。")).toBeVisible();
  expect(api.reset).toHaveBeenCalledWith({ revision: 1 });
  expect(screen.queryByText(/测试时钟生效中/)).not.toBeInTheDocument();
});

it("refetches conflicts and blocks repeated pending changes", async () => {
  let reject!: (cause: Error) => void;
  api.set.mockImplementation(() => new Promise((_, no) => { reject = no; }));
  page(); await screen.findByLabelText("固定业务时间（北京时间）");
  setPickerTime("2026-12-01 00:00:00");
  fireEvent.click(screen.getByRole("button", { name: "启用固定时间" }));
  await waitFor(() => expect(api.set).toHaveBeenCalledTimes(1));
  expect(screen.getByRole("button", { name: "恢复真实时间" })).toBeDisabled();
  api.get.mockResolvedValue({ ...fixed, revision: 7 });
  await act(async () => reject(new ApiError(409, undefined)));
  expect((await screen.findAllByText(/其他管理员已更改时钟/))[0]).toBeVisible();
  expect(screen.getByText(/测试时钟生效中/)).toBeVisible();
});

it("shares polling, skips hidden tabs and reflects server expiry on focus", async () => {
  vi.useFakeTimers(); api.get.mockResolvedValue(fixed); page();
  await act(async () => {}); expect(api.get).toHaveBeenCalledTimes(1);
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
  await act(async () => vi.advanceTimersByTimeAsync(60_000)); expect(api.get).toHaveBeenCalledTimes(1);
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  api.get.mockResolvedValue({ ...real, revision: 1 });
  await act(async () => window.dispatchEvent(new Event("focus")));
  expect(screen.queryByText(/测试时钟生效中/)).not.toBeInTheDocument();
  expect(screen.getByText("真实时间")).toBeVisible();
});

it("keeps an explicit stale banner on network failure and removes it on denial", async () => {
  api.get.mockResolvedValue(fixed); page(); await screen.findByText(/测试时钟生效中/);
  api.get.mockRejectedValue(new TypeError("network")); fireEvent(window, new Event("focus"));
  expect((await screen.findAllByText(/时钟状态刷新失败/))[0]).toBeVisible();
  api.get.mockRejectedValue(new ApiError(403, undefined)); fireEvent(window, new Event("focus"));
  await waitFor(() => expect(screen.queryByText(/测试时钟生效中/)).not.toBeInTheDocument());
});
it("rechecks the server at real expiry without waiting for the next poll", async () => {
  vi.useFakeTimers();
  api.get.mockResolvedValue({ ...fixed, expires_at: "2026-11-10T02:00:10Z" });
  page(); await act(async () => {});
  expect(screen.getByText(/测试时钟生效中/)).toBeVisible();
  api.get.mockResolvedValue({ ...real, revision: 1 });
  await act(async () => vi.advanceTimersByTimeAsync(10_100));
  expect(screen.queryByText(/测试时钟生效中/)).not.toBeInTheDocument();
});
it("uses Ant Design DatePicker instead of native datetime-local and preserves cutoff seconds", async () => {
  page();
  const input = await screen.findByLabelText("固定业务时间（北京时间）");
  expect(input).not.toHaveAttribute("type", "datetime-local");
  setPickerTime("2026-11-03 23:59:59");
  fireEvent.click(screen.getByRole("button", { name: "启用固定时间" }));
  await waitFor(() => expect(api.set).toHaveBeenCalledWith({ business_now: "2026-11-03T23:59:59+08:00", duration_minutes: 120, revision: 0 }));
});
