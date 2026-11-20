import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fullFinanceAccess } from "../../test/financeFixtures";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
import { InvoiceLedger } from "./FinanceLedgers";
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const access = fullFinanceAccess("invoice");
const caps = { ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { invoice: access } };
const rows = [
  { key: "APPLICATION:9", source_type: "APPLICATION", source_id: 9, target_url: "/finance/billing-applications/9", status: "PENDING", source_status: "SUBMITTED", total_amount: "50.00", customer_name: "新申请客户", company_snapshot: {}, created_at: "2026-11-12T08:00:00Z", field_access: access, members: [] },
  { key: "REQUEST:8", source_type: "REQUEST", source_id: 8, target_url: "/invoices/requests/8", status: "PROCESSING", source_status: "PARTIAL", total_amount: "30.00", customer_name: "旧事项客户", company_snapshot: {}, created_at: "2026-11-11T08:00:00Z", field_access: access, members: [] },
  { key: "GROUP:7", source_type: "GROUP", source_id: 7, target_url: "/finance-groups/7", status: "COMPLETED", source_status: "COMPLETED", total_amount: "80.00", customer_name: "合并事项客户", company_snapshot: {}, created_at: "2026-11-10T08:00:00Z", field_access: access, members: [] },
];
beforeEach(() => {
  vi.resetAllMocks(); window.history.replaceState(null, "", "/invoices");
  get.mockImplementation((path: string) => Promise.resolve({ data: path.endsWith("/invoice-matters") ? { count: 41, items: rows, field_access: access } : { count: 0, items: [] }, response: new Response() }));
});
it("defaults to one complete server-paginated matters list and exposes only the two finance tabs", async () => {
  const navigate = vi.fn();
  render(<AppProviders><InvoiceLedger canManage capabilities={caps} navigate={navigate} /></AppProviders>);
  expect(screen.getAllByRole("tab").map(tab => tab.textContent)).toEqual(["开票事项", "历史开票"]);
  expect(await screen.findByText("新申请客户")).toBeVisible();
  for (const [index, path] of ["/finance/billing-applications/9", "/invoices/requests/8", "/finance-groups/7"].entries()) {
    fireEvent.click(screen.getAllByRole("button", { name: "查看详情" })[index]);
    expect(navigate.mock.lastCall?.[0]).toBe(`${path}?return_to=%2Finvoices`);
  }
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance/invoice-matters", expect.objectContaining({ params: { query: expect.objectContaining({ offset: 20, limit: 20 }) } })));
});
it("sends normalized status and search to the server and resets pagination", async () => {
  window.history.replaceState(null, "", "/invoices?matter_page=2");
  render(<AppProviders><InvoiceLedger canManage capabilities={caps} /></AppProviders>);
  await screen.findByText("新申请客户");
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索开票事项" }), { target: { value: "核对" } });
  fireEvent.keyDown(screen.getByRole("searchbox", { name: "搜索开票事项" }), { key: "Enter", code: "Enter" });
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "开票事项状态" }));
  fireEvent.click(await screen.findByText("需补充资料", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance/invoice-matters", expect.objectContaining({ params: { query: expect.objectContaining({ search: "核对", status: "NEEDS_INFO", offset: 0 }) } })));
});
it.each(["applications", "requests", "groups"])("keeps legacy %s links on the unified matters tab", async invoiceTab => {
  window.history.replaceState(null, "", `/invoices?invoice_tab=${invoiceTab}`);
  render(<AppProviders><InvoiceLedger canManage capabilities={caps} /></AppProviders>);
  expect(screen.getByRole("tab", { name: "开票事项" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByText("旧事项客户")).toBeVisible();
});
it("suppresses hidden bookmarked financial filters and values without permission metadata", async () => {
  window.history.replaceState(null, "", "/invoices?matter_search=secret&matter_status=PENDING");
  get.mockResolvedValue({ data: { count: 1, items: [{ ...rows[0], field_access: {} }], field_access: {} }, response: new Response() });
  render(<AppProviders><InvoiceLedger canManage capabilities={{ ...caps, finance_fields: { invoice: {} } }} /></AppProviders>);
  await screen.findByRole("columnheader", { name: "事项" });
  expect(screen.queryByRole("searchbox", { name: "搜索开票事项" })).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "开票事项状态" })).not.toBeInTheDocument();
  expect(screen.queryByText("新申请客户")).not.toBeInTheDocument();
  expect(screen.queryByText("50.00")).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance/invoice-matters", expect.objectContaining({ params: { query: expect.objectContaining({ search: undefined, status: undefined }) } }));
});
it.each(["hidden", "masked"] as const)("does not offer or send amount-derived status filters when amount is %s", async read => {
  window.history.replaceState(null, "", "/invoices?matter_status=PROCESSING");
  const restricted = { ...access, amount: { ...access.amount, read } };
  render(<AppProviders><InvoiceLedger canManage capabilities={{ ...caps, finance_fields: { invoice: restricted } }} /></AppProviders>);
  await screen.findByRole("columnheader", { name: "事项" });
  expect(screen.queryByRole("combobox", { name: "开票事项状态" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance/invoice-matters", expect.objectContaining({ params: { query: expect.objectContaining({ status: undefined }) } }));
});


it.each(["合成客户", "项目甲", "YS-20261117"])("submits search %s and preserves it across pagination", async keyword => {
  render(<AppProviders><InvoiceLedger canManage={false} capabilities={caps} /></AppProviders>);
  const input = await screen.findByRole("searchbox", { name: "搜索开票事项" });
  fireEvent.change(input, { target: { value: ` ${keyword} ` } });
  fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ search: keyword, offset: 0 }));
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ search: keyword, offset: 20 }));
});

it.each(["customer_name", "project_name", "project_code", "acceptance_no"])("revoking %s hides the combined search and suppresses bookmarked filters", async field => {
  window.history.replaceState(null, "", "/invoices?matter_search=private");
  const view = render(<AppProviders><InvoiceLedger canManage={false} capabilities={caps} /></AppProviders>);
  await screen.findByRole("searchbox", { name: "搜索开票事项" });
  view.rerender(<AppProviders><InvoiceLedger canManage={false} capabilities={{ ...caps, finance_fields: { invoice: { ...access, [field]: { ...access[field as keyof typeof access], read: 'hidden' } } } }} /></AppProviders>);
  await waitFor(() => expect(screen.queryByRole("searchbox", { name: "搜索开票事项" })).not.toBeInTheDocument());
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query.search).toBeUndefined());
});
