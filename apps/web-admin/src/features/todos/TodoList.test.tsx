import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { TodoList } from "./TodoList";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { invoiceWorkFixture } from "../../test/invoiceWorkFixture";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
// Startup work has dedicated integration coverage in TodoPage.test.tsx.
vi.mock("./ProjectWorkItems", () => ({ ProjectWorkItems: () => null }));
const row = { id: 8, title: "长名称多语种语音项目", type: "PROJECT_QUOTATION", customer_name: "示例客户", initiator_name: "林清", initiator_department_name: "交付一部", round: 2, status: "PENDING", can_review: true, created_at: "2026-10-29T01:00:00Z", handled_at: null };
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { vi.resetAllMocks(); sessionStorage.clear(); window.history.replaceState(null, "", "/todos"); get.mockResolvedValue(ok({ count: 21, items: [row] })); });

it("shows approval management only with reassignment permission and drops it on revocation", async () => {
  const view = render(<TodoList navigate={vi.fn()} canReassignApprovals />);
  fireEvent.click(screen.getByRole("tab", { name: "审批管理" }));
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith("project-routing-tasks"))).toBe(true));
  expect(screen.queryByRole("tab", { name: "待我处理" })).not.toBeInTheDocument();
  view.rerender(<TodoList navigate={vi.fn()} canReassignApprovals={false} />);
  expect(screen.queryByRole("tab", { name: "审批管理" })).not.toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "待我处理" })).toBeVisible();
});

it("does not fetch management tasks from a bookmarked category without permission", async () => {
  window.history.replaceState(null, "", "/todos?todo_category=MANAGEMENT");
  render(<TodoList navigate={vi.fn()} />);
  await screen.findByText(row.title);
  expect(get.mock.calls.some(([path]) => path.endsWith("project-routing-tasks"))).toBe(false);
});

it("opens an invoice return link ahead of saved categories without stacking other queues", async () => {
  sessionStorage.setItem("mmos.todo-view.category", "NOTIFICATIONS");
  sessionStorage.setItem("mmos.todo-view.scope", "managers");
  window.history.replaceState(null, "", "/todos?todo_category=INVOICE&invoice_todo_search=客户");
  get.mockImplementation(async (path: string) => ok(path.endsWith("capabilities")
    ? { can_view: true, can_supervise: true, can_submit: true }
    : { count: 1, items: [invoiceWorkFixture] }));
  render(<TodoList navigate={vi.fn()} canViewInvoiceTasks canProcessInvoices />);
  expect(await screen.findByRole("table", { name: "待开票事项" })).toBeVisible();
  expect(screen.getByRole("tab", { name: "开票待办" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("tab", { name: "待我处理" })).not.toBeInTheDocument();
  expect(screen.queryByText("启动资料待办")).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => String(path).includes("/approvals/todos") || String(path).includes("supervision"))).toBe(false);
  fireEvent.click(screen.getByRole("tab", { name: "审批待办" }));
  expect(new URLSearchParams(window.location.search).get("todo_category")).toBeNull();
});

it("combines context and omits redundant pending fields without duplicate row navigation", async () => {
  const navigate = vi.fn(); render(<TodoList navigate={navigate} />);
  await screen.findByText(row.title);
  expect(screen.getByText(row.customer_name)).toBeVisible();
  expect(screen.getByText(row.initiator_department_name)).toBeVisible();
  expect(screen.queryByRole("columnheader", { name: "状态" })).not.toBeInTheDocument();
  expect(screen.queryByRole("columnheader", { name: "处理时间" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "处理" }));
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/todos/8");
});

it("resets pagination and switches time and status columns for handled tasks", async () => {
  render(<TodoList navigate={vi.fn()} />);
  await screen.findByText(row.title);
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { tab: "PENDING", offset: 10, limit: 10 } } })));
  fireEvent.click(screen.getByRole("tab", { name: "我已处理" }));
  await screen.findByRole("columnheader", { name: "处理结果" });
  expect(screen.getByRole("columnheader", { name: "处理时间" })).toBeVisible();
  expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { tab: "HANDLED", offset: 0, limit: 10 } } }));
});

it("falls back from retired notification preferences and deep links to approvals", async () => {
  sessionStorage.setItem("mmos.todo-view.category", "NOTIFICATIONS");
  window.history.replaceState(null, "", "/todos?todo_category=NOTIFICATIONS");
  render(<TodoList navigate={vi.fn()} />);
  await screen.findByText(row.title);
  expect(screen.getByRole("tab", { name: "审批待办" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("tab", { name: "通知" })).not.toBeInTheDocument();
});

it("removes loaded task names immediately when permission refresh is denied", async () => {
  render(<TodoList navigate={vi.fn()} />);
  await screen.findByText(row.title);
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(screen.queryByText(row.title)).not.toBeInTheDocument());
  expect(screen.getByRole("tab", { name: "待我处理" })).toBeVisible();
  expect(post).not.toHaveBeenCalled();
});
