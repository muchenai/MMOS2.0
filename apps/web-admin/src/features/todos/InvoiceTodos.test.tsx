import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { invoiceWorkFixture as row } from "../../test/invoiceWorkFixture";
import { InvoiceTodos } from "./InvoiceTodos";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { get.mockReset(); sessionStorage.clear(); window.history.replaceState(null, "", "/todos"); get.mockResolvedValue(ok({ count: 1, items: [row] })); });
afterEach(() => window.history.replaceState(null, "", "/"));

it("groups pending amounts and keeps missing amounts distinct from zero", async () => {
  const items = ["17280.00", "0.00", null].map((amount, id) => ({ ...row, id, current_target_total_amount: amount }));
  get.mockResolvedValue(ok({ count: items.length, items }));
  render(<AppProviders><InvoiceTodos canSearch navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("17,280.00")).toBeVisible();
  expect(screen.getByText("0.00")).toBeVisible();
  expect(screen.getByText("待补充")).toBeVisible();
});

it("shows a concise row and opens the historical request without inline invoice fields", async () => {
  const navigate = vi.fn();
  render(<AppProviders><InvoiceTodos canSearch canProcess navigate={navigate} /></AppProviders>);
  expect(await screen.findByText("客户简称")).toBeInTheDocument();
  expect(screen.getByText("验收项目")).toBeInTheDocument();
  expect(screen.getByText("80.00")).toBeInTheDocument();
  expect(screen.queryByText("发票流水号")).not.toBeInTheDocument();
  expect(screen.queryByText("TAX-1")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "去处理" }));
  const target = new URL(navigate.mock.calls[0][0], window.location.origin);
  expect(target.pathname).toBe("/invoices/requests/5");
  expect(target.searchParams.get("return_to")).toBe("/todos?todo_category=INVOICE");
  expect(navigate).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ params: { query: { offset: 0, limit: 20, pending_startup: false, category: "INVOICE_PENDING", search: "" } } }));
});

it("opens one cross-project item by row click without duplicating its amount", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...row, target_url: "/finance-groups/7", member_count: 2, members: [row.members[0], { ...row.members[0], billing_request_id: 6, project_code: "P8", project_name: "第二项目" }] }] }));
  const navigate = vi.fn();
  render(<AppProviders><InvoiceTodos canSearch canProcess navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByText("验收项目、第二项目"));
  expect(screen.getByText("跨项目合票")).toBeInTheDocument();
  expect(screen.getAllByText("80.00")).toHaveLength(1);
  expect(navigate.mock.calls[0][0]).toContain("/finance-groups/7?return_to=");
});

it("opens the exact PMO billing application and preserves the inbox return target", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...row, target_url: "/finance/billing-applications/19" }] }));
  const navigate = vi.fn();
  render(<AppProviders><InvoiceTodos canSearch canProcess navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "去处理" }));
  const target = new URL(navigate.mock.calls[0][0], window.location.origin);
  expect(target.pathname).toBe("/finance/billing-applications/19");
  expect(target.searchParams.get("return_to")).toBe("/todos?todo_category=INVOICE");
});

it("retains search and page in the return link and resets page on a new search", async () => {
  window.history.replaceState(null, "", "/todos?invoice_todo_page=2&invoice_todo_search=客户");
  get.mockResolvedValue(ok({ count: 21, items: [row] }));
  const navigate = vi.fn();
  render(<AppProviders><InvoiceTodos canSearch canProcess navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "去处理" }));
  const source = new URL(new URL(navigate.mock.calls[0][0], window.location.origin).searchParams.get("return_to")!, window.location.origin);
  expect(source.searchParams.get("invoice_todo_page")).toBe("2");
  expect(source.searchParams.get("invoice_todo_search")).toBe("客户");
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索待开票" }), { target: { value: "P7" } });
  fireEvent.keyDown(screen.getByRole("searchbox", { name: "搜索待开票" }), { key: "Enter", code: "Enter" });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: expect.objectContaining({ offset: 0, search: "P7" }) } })));
  expect(new URLSearchParams(window.location.search).get("invoice_todo_page")).toBeNull();
});

it("marks a hidden amount as restricted without hiding the pending item", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...row, field_access: { ...row.field_access, amount: { read: 'hidden', editable: false, exportable: false } } }] }));
  render(<AppProviders><InvoiceTodos navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('客户简称')).toBeInTheDocument();
  expect(screen.getByRole('cell', { name: '无权限' })).toBeInTheDocument();
  expect(screen.queryByText('80.00')).not.toBeInTheDocument();
});

it("drops an old bookmark keyword from requests and return links without keyword access", async () => {
  window.history.replaceState(null, '', '/todos?todo_category=INVOICE&invoice_todo_search=旧关键词');
  const navigate = vi.fn();
  render(<AppProviders><InvoiceTodos navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  expect(screen.queryByRole('searchbox', { name: '搜索待开票' })).not.toBeInTheDocument();
  expect(screen.getByText(/按关键词搜索需完整查看/)).toBeInTheDocument();
  expect(get.mock.calls.map(([, options]) => options.params.query.search)).toEqual([undefined]);
  expect(new URLSearchParams(window.location.search).has('invoice_todo_search')).toBe(false);
  expect(new URL(navigate.mock.calls[0][0], window.location.origin).searchParams.get('return_to')).toBe('/todos?todo_category=INVOICE');
});

it('keeps a rejected invoice list closed across a permission refresh until manual retry', async () => {
  get.mockResolvedValueOnce({ response: new Response(null, { status: 403 }), error: { detail: '无权限' } });
  const navigate = vi.fn();
  const panel = (permissionsLoading: boolean) => <AppProviders><InvoiceTodos navigate={navigate} canSearch permissionsLoading={permissionsLoading} /></AppProviders>;
  const { rerender } = render(panel(false));
  await screen.findByText('当前无权访问或记录不存在，已清除页面资料。');
  rerender(panel(true));
  await act(async () => { await new Promise<void>(resolve => setTimeout(resolve, 0)); });
  rerender(panel(false));
  expect(get).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: /^重\s*试$/ }));
  expect(await screen.findByText('客户简称')).toBeVisible();
  expect(get).toHaveBeenCalledTimes(2);
});

it("offers a read-only detail action without invoice registration authority", async () => {
  render(<AppProviders><InvoiceTodos navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "查看详情" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "去处理" })).not.toBeInTheDocument();
});

it("clears the list when invoice processing has completed", async () => {
  get.mockResolvedValue(ok({ count: 0, items: [] }));
  render(<AppProviders><InvoiceTodos navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("暂无待开票申请")).toBeInTheDocument();
});

it("triggers a single navigation on action button click and restores search and page on bare /todos return", async () => {
  get.mockResolvedValue(ok({ count: 25, items: [row] }));
  const navigate = vi.fn();
  const view = render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/todos">
        <InvoiceTodos canSearch canProcess navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("客户简称");
  const searchBox = screen.getByRole("searchbox", { name: "搜索待开票" });
  fireEvent.change(searchBox, { target: { value: "客户" } });
  fireEvent.keyDown(searchBox, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(new URLSearchParams(window.location.search).get("invoice_todo_search")).toBe("客户"));
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(new URLSearchParams(window.location.search).get("invoice_todo_page")).toBe("2"));
  fireEvent.click(screen.getByRole("button", { name: "去处理" }));
  expect(navigate).toHaveBeenCalledTimes(1);
  view.unmount();

  // Bare /todos return restores persisted search & page and mirrors URL.
  window.history.replaceState(null, "", "/todos");
  render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/todos">
        <InvoiceTodos canSearch canProcess navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({
    params: { query: expect.objectContaining({ offset: 20, search: "客户" }) },
  })));
  expect(screen.getByRole("searchbox", { name: "搜索待开票" })).toHaveValue("客户");
  expect(new URLSearchParams(window.location.search).get("invoice_todo_search")).toBe("客户");
  expect(new URLSearchParams(window.location.search).get("invoice_todo_page")).toBe("2");
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(screen.getByRole("searchbox", { name: "搜索待开票" })).toHaveValue(""));
  expect(new URLSearchParams(window.location.search).get("invoice_todo_search")).toBeNull();
});

it("keeps the same search input element mounted and focused after submitting a search", async () => {
  render(<AppProviders><InvoiceTodos canSearch canProcess navigate={vi.fn()} /></AppProviders>);
  const searchInput = await screen.findByRole("searchbox", { name: "搜索待开票" });
  searchInput.focus();
  fireEvent.change(searchInput, { target: { value: "P7" } });
  fireEvent.keyDown(searchInput, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: expect.objectContaining({ search: "P7" }) } })));
  expect(screen.getByRole("searchbox", { name: "搜索待开票" })).toBe(searchInput);
  expect(document.activeElement).toBe(searchInput);
});

it("deduplicates cross-project invoice members by stable project_id even when project_code is masked or blank", async () => {
  get.mockResolvedValue(ok({
    count: 1,
    items: [{
      ...row,
      member_count: 2,
      members: [
        { ...row.members[0], project_id: 101, billing_request_id: 5, project_code: "***", project_name: "项目甲" },
        { ...row.members[0], project_id: 102, billing_request_id: 6, project_code: "***", project_name: "项目乙" },
      ],
    }],
  }));
  render(<AppProviders><InvoiceTodos canSearch canProcess navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("项目甲、项目乙")).toBeVisible();
  const before = get.mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: /刷\s*新/ }));
  await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(before));
});
