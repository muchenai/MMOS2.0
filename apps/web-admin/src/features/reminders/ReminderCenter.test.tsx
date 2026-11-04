import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ReminderCenter } from "./ReminderCenter";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const reminder = { id: 8, kind: "OUTPUT_SYNC_FAILED", title: "产出同步失败", reason: "请检查表格权限", project_id: 12, project_name: "测试项目", first_occurred_at: "2026-11-04T02:00:00Z", last_occurred_at: "2026-11-04T02:00:00Z", resolved_at: null, is_read: false, target_url: "/projects/12", action_label: "查看项目", severity: "warning" };
beforeEach(() => {
  get.mockReset(); post.mockReset();
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 1 } : { count: 1, unread_count: 1, items: [reminder] }));
  post.mockResolvedValue(ok({ ok: true }));
});
afterEach(() => vi.useRealTimers());
const mount = () => { const navigate = vi.fn(); render(<AppProviders><ReminderCenter navigate={navigate} /></AppProviders>); return navigate; };

it("opens unhandled reminders and keeps a read reminder unresolved", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "提醒，1 条未读" }));
  expect(await screen.findByText("产出同步失败")).toBeVisible();
  expect(screen.getByRole("tab", { name: "未处理" })).toHaveAttribute("aria-selected", "true");
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 0 } : { count: 1, unread_count: 0, items: [{ ...reminder, is_read: true }] }));
  fireEvent.click(screen.getByRole("button", { name: "标记已读" }));
  expect(await screen.findByText("已读")).toBeVisible();
  expect(screen.getByText("产出同步失败")).toBeVisible();
  expect(screen.getByText("未处理", { selector: ".ant-tag" })).toBeVisible();
});

it("switches filters and navigates using the server authorized destination", async () => {
  const navigate = mount();
  fireEvent.click(await screen.findByRole("button", { name: "提醒，1 条未读" }));
  await screen.findByText("产出同步失败");
  get.mockResolvedValue(ok({ count: 0, unread_count: 0, items: [] }));
  fireEvent.click(screen.getByRole("tab", { name: "已解决" }));
  expect(await screen.findByText("暂无已解决提醒")).toBeVisible();
  get.mockResolvedValue(ok({ count: 1, unread_count: 1, items: [reminder] }));
  fireEvent.click(screen.getByRole("tab", { name: "全部" }));
  fireEvent.click(await screen.findByRole("button", { name: "查看项目" }));
  expect(navigate).toHaveBeenCalledWith("/projects/12");
});

it("marks all read and refreshes the unread badge even when an old count is pending", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "提醒，1 条未读" }));
  await screen.findByText("产出同步失败");
  let resolveOld: (value: unknown) => void = () => undefined;
  get.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
  act(() => { document.dispatchEvent(new Event("visibilitychange")); });
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 0 } : { count: 1, unread_count: 0, items: [{ ...reminder, is_read: true }] }));
  fireEvent.click(screen.getByRole("button", { name: "全部标记已读" }));
  expect(await screen.findByRole("button", { name: "提醒，0 条未读" })).toBeVisible();
  await act(async () => { resolveOld(ok({ unread_count: 10 })); });
  expect(screen.getByRole("button", { name: "提醒，0 条未读" })).toBeVisible();
  expect(screen.getByText("产出同步失败")).toBeVisible();
  expect(screen.getByText("已读")).toBeVisible();
});

it("paginates reminders and resets pagination when switching filters", async () => {
  get.mockImplementation(async (path: string, options: { params?: { query?: { offset: number } } }) => ok(path.endsWith("unread-count") ? { unread_count: 21 } : { count: 21, unread_count: 21, items: [{ ...reminder, title: options.params?.query?.offset ? "第二页提醒" : "第一页提醒" }] }));
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "提醒，21 条未读" }));
  await screen.findByText("第一页提醒");
  fireEvent.click(screen.getByTitle("2"));
  expect(await screen.findByText("第二页提醒")).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "未读" }));
  expect(await screen.findByText("第一页提醒")).toBeVisible();
});

it("shows recoverable list failures without permission refresh events", async () => {
  const refresh = vi.fn(); window.addEventListener("erp:permissions-changed", refresh);
  mount();
  await screen.findByRole("button", { name: "提醒，1 条未读" });
  get.mockResolvedValue({ error: { detail: "无此操作权限" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole("button", { name: "提醒，1 条未读" }));
  expect(await screen.findByText("无此操作权限")).toBeVisible();
  expect(screen.getByRole("button", { name: /重\s*试/ })).toBeVisible();
  expect(refresh).not.toHaveBeenCalled();
  window.removeEventListener("erp:permissions-changed", refresh);
});

it("discards pre-permission count responses and removes revoked list data", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "提醒，1 条未读" }));
  await screen.findByText("产出同步失败");
  let resolveOld: (value: unknown) => void = () => undefined;
  get.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
  act(() => { document.dispatchEvent(new Event("visibilitychange")); });
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 0 } : { count: 0, unread_count: 0, items: [] }));
  act(() => { window.dispatchEvent(new Event("erp:permissions-changed")); });
  expect(await screen.findByText("暂无未处理提醒")).toBeVisible();
  await act(async () => { resolveOld(ok({ unread_count: 99 })); });
  expect(screen.getByRole("button", { name: "提醒，0 条未读" })).toBeVisible();
  expect(screen.queryByText("产出同步失败")).not.toBeInTheDocument();
});

it("polls only while visible and never overlaps an in-flight count", async () => {
  vi.useFakeTimers();
  let resolve: (value: unknown) => void = () => undefined;
  get.mockImplementation(() => new Promise(value => { resolve = value; }));
  mount();
  await act(async () => { await vi.advanceTimersByTimeAsync(120000); });
  expect(get).toHaveBeenCalledTimes(1);
  await act(async () => { resolve(ok({ unread_count: 2 })); });
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
  await act(async () => { await vi.advanceTimersByTimeAsync(60000); });
  expect(get).toHaveBeenCalledTimes(1);
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
  expect(get).toHaveBeenCalledTimes(2);
});
