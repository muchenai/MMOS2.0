import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ReminderCenter } from "./ReminderCenter";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const reminder = { id: "reminder:8", category: "output", is_anomaly: true, kind: "OUTPUT_SYNC_FAILED", title: "产出同步失败", reason: "请检查表格权限", project_id: 12, project_name: "测试项目", first_occurred_at: "2026-11-04T02:00:00Z", last_occurred_at: "2026-11-04T02:00:00Z", resolved_at: null, is_read: false, target_url: "/projects/12", action_label: "查看项目", severity: "warning" };
beforeEach(() => {
  get.mockReset(); post.mockReset();
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 1 } : { count: 1, unread_count: 1, items: [reminder] }));
  post.mockResolvedValue(ok({ ok: true }));
});
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });
// jsdom has no layout engine; Popover position/visibility are verified by the browser fixture.
const mount = () => { const navigate = vi.fn(); render(<AppProviders><ReminderCenter navigate={navigate} /></AppProviders>); return navigate; };

it("shows category buttons and preserves unread status when changing category", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  await screen.findByText("产出同步失败");
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  expect(screen.queryByText("已读不代表问题已解决")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "全部分类" })).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(screen.getByRole("tab", { name: "未读" }));
  await screen.findByText("产出同步失败");
  fireEvent.click(screen.getByRole("button", { name: "经营数据" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.stringContaining("/notifications"), expect.objectContaining({ params: { query: { status: "unread", offset: 0, category: "operating", limit: 20 } }, signal: expect.any(AbortSignal) })));
  expect(screen.getByRole("button", { name: "经营数据" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("tab", { name: "未读" })).toHaveAttribute("aria-selected", "true");
});

it("keeps the resolved tab available when switching to project dynamics", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  await screen.findByText("产出同步失败");
  fireEvent.click(screen.getByRole("tab", { name: "已解决" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.stringContaining("/notifications"), expect.objectContaining({ params: { query: { status: "resolved", offset: 0, category: "all", limit: 20 } }, signal: expect.any(AbortSignal) })));
  expect(screen.getByRole("tab", { name: "已解决" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "项目动态" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.stringContaining("/notifications"), expect.objectContaining({ params: { query: { status: "resolved", offset: 0, category: "project", limit: 20 } }, signal: expect.any(AbortSignal) })));
  expect(screen.getByRole("tab", { name: "已解决" })).toHaveAttribute("aria-selected", "true");
});

it("scopes read-all to the selected category after popconfirm and shows unread total", async () => {
  const navigate = mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  await screen.findByText("产出同步失败");
  expect(screen.getByText("未读 1 条")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "查看项目" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "产出同步" }));
  await screen.findByText("产出同步失败");
  fireEvent.click(screen.getByRole("button", { name: "全部标为已读" }));
  expect(post).not.toHaveBeenCalled();
  expect(await screen.findByText(/仅标记当前分类为已读/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "确认标为已读" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/read-all"), { params: { query: { category: "output" } } }));
  expect(navigate).not.toHaveBeenCalled();
});

it("opens unhandled reminders and keeps a read reminder unresolved", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  await waitFor(async () => expect(await screen.findByText("产出同步失败")).toBeInTheDocument());
  expect(screen.getByRole("tab", { name: "全部通知" })).toHaveAttribute("aria-selected", "true");
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 0 } : { count: 1, unread_count: 0, items: [{ ...reminder, is_read: true }] }));
  fireEvent.click(screen.getByRole("button", { name: "标记已读" }));
  await waitFor(async () => expect(await screen.findByText("已读")).toBeInTheDocument());
  await waitFor(async () => expect(screen.getByText("产出同步失败")).toBeInTheDocument());
  await waitFor(async () => expect(screen.getByText("待处理", { selector: ".ant-tag" })).toBeInTheDocument());
});

it("switches filters and navigates using the server authorized destination", async () => {
  const navigate = mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  await screen.findByText("产出同步失败");
  get.mockResolvedValue(ok({ count: 0, unread_count: 0, items: [] }));
  fireEvent.click(screen.getByRole("tab", { name: "未读" }));
  await waitFor(async () => expect(await screen.findByText("暂无未读通知")).toBeInTheDocument());
  get.mockResolvedValue(ok({ count: 1, unread_count: 1, items: [reminder] }));
  fireEvent.click(screen.getByRole("tab", { name: "全部通知" }));
  fireEvent.click(await screen.findByRole("button", { name: /产出同步失败，查看项目/ }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/projects/12"));
  expect(post).toHaveBeenCalledTimes(1);
});

it("marks all read and refreshes the unread badge even when an old count is pending", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  await screen.findByText("产出同步失败");
  let resolveOld: (value: unknown) => void = () => undefined;
  get.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
  act(() => { document.dispatchEvent(new Event("visibilitychange")); });
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 0 } : { count: 1, unread_count: 0, items: [{ ...reminder, is_read: true }] }));
  fireEvent.click(screen.getByRole("button", { name: "全部标为已读" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认标为已读" }));
  await waitFor(async () => expect(await screen.findByRole("button", { name: "通知，0 条未读" })).toBeInTheDocument());
  await act(async () => { resolveOld(ok({ unread_count: 10 })); });
  await waitFor(async () => expect(screen.getByRole("button", { name: "通知，0 条未读" })).toBeInTheDocument());
  await waitFor(async () => expect(screen.getByText("产出同步失败")).toBeInTheDocument());
  await waitFor(async () => expect(screen.getByText("已读")).toBeInTheDocument());
});

it("paginates reminders and resets pagination when switching filters", async () => {
  get.mockImplementation(async (path: string, options: { params?: { query?: { offset: number } } }) => ok(path.endsWith("unread-count") ? { unread_count: 21 } : { count: 21, unread_count: 21, items: [{ ...reminder, id: options.params?.query?.offset ? "reminder:9" : "reminder:8", title: options.params?.query?.offset ? "第二页提醒" : "第一页提醒" }] }));
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，21 条未读" }));
  await screen.findByText("第一页提醒");
  fireEvent.click(screen.getByRole("button", { name: "加载更多" }));
  await waitFor(async () => expect(await screen.findByText("第二页提醒")).toBeInTheDocument());
  fireEvent.click(screen.getByRole("tab", { name: "未读" }));
  await waitFor(async () => expect(await screen.findByText("第一页提醒")).toBeInTheDocument());
});

it("shows recoverable list failures without permission refresh events", async () => {
  const refresh = vi.fn(); window.addEventListener("erp:permissions-changed", refresh);
  mount();
  await screen.findByRole("button", { name: "通知，1 条未读" });
  get.mockResolvedValue({ error: { detail: "无此操作权限" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole("button", { name: "通知，1 条未读" }));
  await waitFor(async () => expect(await screen.findByText("无此操作权限")).toBeInTheDocument());
  await waitFor(async () => expect(screen.getByRole("button", { name: /重\s*试/ })).toBeInTheDocument());
  expect(refresh).not.toHaveBeenCalled();
  window.removeEventListener("erp:permissions-changed", refresh);
});

it("discards pre-permission count responses and removes revoked list data", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  await screen.findByText("产出同步失败");
  let resolveOld: (value: unknown) => void = () => undefined;
  get.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
  act(() => { document.dispatchEvent(new Event("visibilitychange")); });
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 0 } : { count: 0, unread_count: 0, items: [] }));
  act(() => { window.dispatchEvent(new Event("erp:permissions-changed")); });
  await waitFor(async () => expect(await screen.findByText("暂无通知")).toBeInTheDocument());
  await act(async () => { resolveOld(ok({ unread_count: 99 })); });
  await waitFor(async () => expect(screen.getByRole("button", { name: "通知，0 条未读" })).toBeInTheDocument());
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

it("closes with Escape and toggles with the bell without a drawer mask", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  await waitFor(async () => expect(await screen.findByRole("dialog", { name: "通知中心" })).toBeInTheDocument());
  expect(document.querySelector(".ant-drawer-mask")).toBeNull();
  fireEvent.keyDown(document, { key: "Escape" });
  await waitFor(() => expect(screen.getByRole("button", { name: "通知，1 条未读" })).toHaveAttribute("aria-expanded", "false"));
  fireEvent.click(screen.getByRole("button", { name: "通知，1 条未读" }));
  await screen.findByRole("dialog");
  fireEvent.click(screen.getByRole("button", { name: "通知，1 条未读" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "通知，1 条未读" })).toHaveAttribute("aria-expanded", "false"));
});

it("reads a runtime row without a destination and does not mark a normal dynamic as pending", async () => {
  const item = { ...reminder, id: "project:2", title: "项目已立项", is_anomaly: false, target_url: "" };
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 1 } : { count: 1, unread_count: 1, items: [item] }));
  const navigate = mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  await screen.findByText("项目已立项");
  expect(screen.queryByText("待处理", { selector: ".ant-tag" })).not.toBeInTheDocument();
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 0 } : { count: 1, unread_count: 0, items: [{ ...item, is_read: true }] }));
  fireEvent.click(screen.getByRole("button", { name: /项目已立项/ }));
  await screen.findByText("已读");
  expect(navigate).not.toHaveBeenCalled();
});

it("blocks filter changes while a read is pending and refreshes once it completes", async () => {
  let finish: (value: unknown) => void = () => undefined;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  fireEvent.click(await screen.findByRole("button", { name: "标记已读" }));
  expect(screen.getByRole("tab", { name: "未读" })).toHaveAttribute("aria-disabled", "true");
  expect(screen.getByRole("button", { name: "产出同步" })).toBeDisabled();
  fireEvent.click(screen.getByRole("tab", { name: "未读" }));
  expect(screen.getByRole("tab", { name: "全部通知" })).toHaveAttribute("aria-selected", "true");
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 0 } : { count: 1, unread_count: 0, items: [{ ...reminder, is_read: true }] }));
  await act(async () => finish(ok({ ok: true })));
  await screen.findByRole("button", { name: "通知，0 条未读" });
  expect(await screen.findByText("已读")).toBeInTheDocument();
});

it("does not navigate if permission is revoked during mark read", async () => {
  let finish: (value: unknown) => void = () => undefined;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  const navigate = mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，1 条未读" }));
  fireEvent.click(await screen.findByRole("button", { name: /产出同步失败，查看项目/ }));
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 1 } : { count: 0, unread_count: 0, items: [] }));
  act(() => window.dispatchEvent(new Event("erp:permissions-changed")));
  await screen.findByText("暂无通知");
  get.mockImplementation(async (path: string) => ok(path.endsWith("unread-count") ? { unread_count: 0 } : { count: 0, unread_count: 0, items: [] }));
  await act(async () => finish(ok({ ok: true })));
  await screen.findByRole("button", { name: "通知，0 条未读" });
  expect(navigate).not.toHaveBeenCalled();
  expect(screen.queryByText("产出同步失败")).not.toBeInTheDocument();
});

it("cleans todo_category=NOTIFICATIONS on close and responds to in-app locationSearch changes", async () => {
  window.history.replaceState(null, "", "/todos?todo_category=NOTIFICATIONS&keep=1");
  const { rerender } = render(<AppProviders><ReminderCenter navigate={vi.fn()} locationSearch="?todo_category=NOTIFICATIONS&keep=1" /></AppProviders>);
  await screen.findByRole("dialog", { name: "通知中心" });
  fireEvent.click(screen.getByRole("button", { name: "关闭通知中心" }));
  await waitFor(() => expect(new URLSearchParams(window.location.search).get("todo_category")).toBeNull());
  expect(new URLSearchParams(window.location.search).get("keep")).toBe("1");

  window.history.replaceState(null, "", "/todos?todo_category=NOTIFICATIONS");
  rerender(<AppProviders><ReminderCenter navigate={vi.fn()} locationSearch="?todo_category=NOTIFICATIONS" /></AppProviders>);
  expect(await screen.findByRole("dialog", { name: "通知中心" })).toBeInTheDocument();
  window.history.replaceState(null, "", "/");
});

it("does not flash badge to zero when opening bell and hides unread dot for resolved anomalies", async () => {
  const resolved = { ...reminder, id: "reminder:9", title: "已恢复同步告警", resolved_at: "2026-11-05T02:00:00Z", is_read: false };
  let resolveCount: (value: unknown) => void = () => undefined;
  let countCall = 0;
  get.mockImplementation((path: string) => {
    if (path.endsWith("unread-count")) {
      countCall += 1;
      if (countCall === 1) return Promise.resolve(ok({ unread_count: 5 }));
      return new Promise(resolve => { resolveCount = resolve; });
    }
    return Promise.resolve(ok({ count: 1, unread_count: 0, items: [resolved] }));
  });
  mount();
  const bell = await screen.findByRole("button", { name: "通知，5 条未读" });
  fireEvent.click(bell);
  // While the refreshed unread-count request is pending, the badge keeps 5 instead of flashing to 0.
  expect(screen.getByRole("button", { name: "通知，5 条未读" })).toBeInTheDocument();
  expect(await screen.findByText("已恢复同步告警")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "标记已读" })).not.toBeInTheDocument();
  expect(screen.getByText("已解决", { selector: ".ant-tag" })).toBeInTheDocument();
  await act(async () => resolveCount(ok({ unread_count: 4 })));
  expect(await screen.findByRole("button", { name: "通知，4 条未读" })).toBeInTheDocument();
});

it("avoids duplicate alerts on 403 mark-read and preserves loaded items on loadMore failure", async () => {
  let pageCall = 0;
  get.mockImplementation(async (path: string, options: { params?: { query?: { offset: number } } }) => {
    if (path.endsWith("unread-count")) return ok({ unread_count: 21 });
    pageCall += 1;
    if (options.params?.query?.offset) {
      return { response: new Response(null, { status: 500 }), error: { detail: "下一页加载失败" } };
    }
    if (pageCall === 1) return ok({ count: 21, unread_count: 21, items: [reminder] });
    return { response: new Response(null, { status: 403 }), error: { detail: "权限已变更" } };
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "通知，21 条未读" }));
  await screen.findByText("产出同步失败");
  // Load more fails -> preserves existing list item and keeps 加载更多 button.
  fireEvent.click(screen.getByRole("button", { name: "加载更多" }));
  expect(await screen.findByText("下一页加载失败")).toBeInTheDocument();
  expect(screen.getByText("产出同步失败")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /加载更多/ })).toBeInTheDocument();

  // Trigger 403 on mark-read -> only one alert is rendered, not stacked double red boxes.
  post.mockResolvedValueOnce({ response: new Response(null, { status: 403 }), error: { detail: "权限已变更" } });
  fireEvent.click(screen.getByRole("button", { name: "标记已读" }));
  await waitFor(() => expect(screen.getAllByRole("alert")).toHaveLength(1));
});
