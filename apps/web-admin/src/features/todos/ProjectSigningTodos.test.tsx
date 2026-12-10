import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import TodoPage from "./TodoPage";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { TODO_CHANGED } from "./api";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const item = { id: 7, project_id: 12, project_code: "PRJ12", project_name: "待签单项目", customer_name: "客户甲", pm_name: "项目经理乙", created_at: "2026-10-28T02:00:00Z", status: "OPEN", target_url: "/projects/12/signing" };
beforeEach(() => { get.mockReset(); sessionStorage.clear(); get.mockImplementation(async (path: string) => ok(path.endsWith("project-signing-todos") ? { count: 21, items: [item] } : { count: 0, items: [] })); });
it("shows the signing pool only for authorized management and opens project signing directly", async () => {
  const navigate = vi.fn();
  render(<TodoPage path="/todos" navigate={navigate} canManageSigning />);
  fireEvent.click(await screen.findByRole("tab", { name: "签单待办" }));
  await screen.findByText("待签单项目");
  fireEvent.click(screen.getByRole("button", { name: "填写签单" }));
  expect(navigate).toHaveBeenCalledWith("/projects/12/signing");
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/project-signing-todos", expect.objectContaining({ params: { query: { offset: 10, limit: 10 } } })));
});
it("never fetches signing tasks for PM", async () => {
  render(<TodoPage path="/todos" navigate={vi.fn()} />);
  await screen.findByRole("tab", { name: "审批待办" });
  expect(screen.queryByRole("tab", { name: "签单待办" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("project-signing-todos"))).toBe(false);
});
it("refreshes signing tasks after a save event and clears rows after revoked access", async () => {
  const view = render(<TodoPage path="/todos" navigate={vi.fn()} canManageSigning />);
  fireEvent.click(await screen.findByRole("tab", { name: "签单待办" }));
  await screen.findByText("待签单项目");
  get.mockResolvedValue(ok({ count: 0, items: [] }));
  act(() => window.dispatchEvent(new Event(TODO_CHANGED)));
  await waitFor(() => expect(screen.queryByText("待签单项目")).not.toBeInTheDocument());
  get.mockResolvedValue(ok({ count: 1, items: [item] }));
  act(() => window.dispatchEvent(new Event(TODO_CHANGED)));
  await screen.findByText("待签单项目");
  let finish!: (value: unknown) => void;
  get.mockImplementation((path: string) => path.endsWith('project-signing-todos')
    ? new Promise(resolve => { finish = resolve; })
    : Promise.resolve(ok({ count: 0, items: [] })));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(screen.queryByText("待签单项目")).not.toBeInTheDocument();
  view.rerender(<TodoPage path="/todos" navigate={vi.fn()} canManageSigning={false} />);
  await act(async () => finish(ok({ count: 1, items: [item] })));
  expect(screen.queryByText("待签单项目")).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "签单待办" })).not.toBeInTheDocument();
});

it("shows total count, supports search & refresh, and opens signing page on row click", async () => {
  const navigate = vi.fn();
  render(<TodoPage path="/todos" navigate={navigate} canManageSigning />);
  fireEvent.click(await screen.findByRole("tab", { name: "签单待办" }));
  await screen.findByText("待签单项目");
  expect(screen.getByText("共 21 项")).toBeVisible();
  const search = screen.getByRole("searchbox", { name: "搜索签单待办" });
  fireEvent.change(search, { target: { value: "PRJ12" } });
  fireEvent.keyDown(search, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/project-signing-todos", expect.objectContaining({
    params: { query: { offset: 0, limit: 10, search: "PRJ12" } },
  })));
  fireEvent.click(screen.getByText("待签单项目"));
  expect(navigate).toHaveBeenCalledWith("/projects/12/signing");
  const callsBeforeRefresh = get.mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: /刷\s*新/ }));
  await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(callsBeforeRefresh));
});
