import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { fullFinanceAccess } from "../../test/financeFixtures";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
import { InvoiceLedger } from "./FinanceLedgers";
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const access = fullFinanceAccess("invoice");
// 开票申请仍以查看项目为前提（FIN-019 只解绑发票、回款台账）。
const caps = { ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { invoice: access }, operations: { "annotation.view_project": true } };
const rows = [
  { key: "APPLICATION:9", source_type: "APPLICATION", source_id: 9, target_url: "/finance/billing-applications/9", status: "PENDING", source_status: "SUBMITTED", total_amount: "50.00", customer_name: "新申请客户", company_snapshot: {}, created_at: "2026-11-12T08:00:00Z", field_access: access, members: [] },
  { key: "REQUEST:8", source_type: "REQUEST", source_id: 8, target_url: "/invoices/requests/8", status: "PROCESSING", source_status: "PARTIAL", total_amount: "30.00", customer_name: "旧事项客户", company_snapshot: {}, created_at: "2026-11-11T08:00:00Z", field_access: access, members: [] },
  { key: "GROUP:7", source_type: "GROUP", source_id: 7, target_url: "/finance-groups/7", status: "COMPLETED", source_status: "COMPLETED", total_amount: "80.00", customer_name: "合并事项客户", company_snapshot: {}, created_at: "2026-11-10T08:00:00Z", field_access: access, members: [] },
];
beforeEach(() => {
  vi.resetAllMocks();
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/invoices");
  get.mockImplementation((path: string) => Promise.resolve({ data: path.endsWith("/invoice-matters") ? { count: 41, items: rows, field_access: access } : { count: 0, items: [] }, response: new Response() }));
});
it("defaults to one complete server-paginated matters list and exposes only the two finance tabs", async () => {
  const navigate = vi.fn();
  render(<AppProviders><InvoiceLedger canManage capabilities={caps} navigate={navigate} /></AppProviders>);
  expect(screen.getAllByRole("tab").map(tab => tab.textContent)).toEqual(["开票申请", "发票"]);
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
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索开票申请" }), { target: { value: "核对" } });
  fireEvent.keyDown(screen.getByRole("searchbox", { name: "搜索开票申请" }), { key: "Enter", code: "Enter" });
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "开票申请状态" }));
  fireEvent.click(await screen.findByText("需补充资料", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance/invoice-matters", expect.objectContaining({ params: { query: expect.objectContaining({ search: "核对", status: "NEEDS_INFO", offset: 0 }) } })));
});
it.each(["applications", "requests", "groups"])("keeps legacy %s links on the unified matters tab", async invoiceTab => {
  window.history.replaceState(null, "", `/invoices?invoice_tab=${invoiceTab}`);
  render(<AppProviders><InvoiceLedger canManage capabilities={caps} /></AppProviders>);
  expect(screen.getByRole("tab", { name: "开票申请" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByText("旧事项客户")).toBeVisible();
});
it("suppresses hidden bookmarked financial filters and values without permission metadata", async () => {
  window.history.replaceState(null, "", "/invoices?matter_search=secret&matter_status=PENDING");
  get.mockResolvedValue({ data: { count: 1, items: [{ ...rows[0], field_access: {} }], field_access: {} }, response: new Response() });
  render(<AppProviders><InvoiceLedger canManage capabilities={{ ...caps, finance_fields: { invoice: {} } }} /></AppProviders>);
  await screen.findByRole("columnheader", { name: "事项" });
  expect(screen.queryByRole("searchbox", { name: "搜索开票申请" })).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "开票申请状态" })).not.toBeInTheDocument();
  expect(screen.queryByText("新申请客户")).not.toBeInTheDocument();
  expect(screen.queryByText("50.00")).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance/invoice-matters", expect.objectContaining({ params: { query: expect.objectContaining({ search: undefined, status: undefined }) } }));
});
it.each(["hidden", "masked"] as const)("does not offer or send amount-derived status filters when amount is %s", async read => {
  window.history.replaceState(null, "", "/invoices?matter_status=PROCESSING");
  const restricted = { ...access, amount: { ...access.amount, read } };
  render(<AppProviders><InvoiceLedger canManage capabilities={{ ...caps, finance_fields: { invoice: restricted } }} /></AppProviders>);
  await screen.findByRole("columnheader", { name: "事项" });
  expect(screen.queryByRole("combobox", { name: "开票申请状态" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance/invoice-matters", expect.objectContaining({ params: { query: expect.objectContaining({ status: undefined }) } }));
});


it.each(["合成客户", "项目甲", "YS-20261117"])("submits search %s and preserves it across pagination", async keyword => {
  render(<AppProviders><InvoiceLedger canManage={false} capabilities={caps} /></AppProviders>);
  const input = await screen.findByRole("searchbox", { name: "搜索开票申请" });
  fireEvent.change(input, { target: { value: ` ${keyword} ` } });
  fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ search: keyword, offset: 0 }));
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ search: keyword, offset: 20 }));
});

it.each(["customer_name", "project_name", "project_code", "acceptance_no"])("revoking %s hides the combined search and suppresses bookmarked filters", async field => {
  window.history.replaceState(null, "", "/invoices?matter_search=private");
  const view = render(<AppProviders><InvoiceLedger canManage={false} capabilities={caps} /></AppProviders>);
  await screen.findByRole("searchbox", { name: "搜索开票申请" });
  view.rerender(<AppProviders><InvoiceLedger canManage={false} capabilities={{ ...caps, finance_fields: { invoice: { ...access, [field]: { ...access[field as keyof typeof access], read: 'hidden' } } } }} /></AppProviders>);
  await waitFor(() => expect(screen.queryByRole("searchbox", { name: "搜索开票申请" })).not.toBeInTheDocument());
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query.search).toBeUndefined());
});

it.each(["application_search", "billing_search"])("clears legacy %s param permanently when resetting filters", async legacyParam => {
  window.history.replaceState(null, "", `/invoices?${legacyParam}=OLD-KEY`);
  const view = render(
    <AppProviders>
      <PilotNavigationProvider path="/invoices" userId={1}>
        <InvoiceLedger canManage={false} capabilities={caps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  const input = await screen.findByRole("searchbox", { name: "搜索开票申请" });
  expect(input).toHaveValue("OLD-KEY");
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ search: "", offset: 0 }));
  expect(input).toHaveValue("");
  expect(window.location.search).toBe("");
  view.unmount();

  render(
    <AppProviders>
      <PilotNavigationProvider path="/invoices" userId={1}>
        <InvoiceLedger canManage={false} capabilities={caps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("searchbox", { name: "搜索开票申请" })).toHaveValue("");
});

it("restores saved invoice tab on bare breadcrumb return and lets explicit URL override", async () => {
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/invoices" userId={1}>
        <InvoiceLedger canManage={false} capabilities={caps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: "发票" }));
  await screen.findByRole("columnheader", { name: "发票号码" });
  first.unmount();

  // Bare breadcrumb return to /invoices restores the saved "invoices" tab and mirrors URL.
  window.history.replaceState(null, "", "/invoices");
  const second = render(
    <AppProviders>
      <PilotNavigationProvider path="/invoices" userId={1}>
        <InvoiceLedger canManage={false} capabilities={caps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "发票" })).toHaveAttribute("aria-selected", "true");
  expect(new URLSearchParams(window.location.search).get("invoice_tab")).toBe("invoices");
  second.unmount();

  // Explicit deep link from FinanceHome overrides the saved tab.
  window.history.replaceState(null, "", "/invoices?invoice_tab=matters&matter_status=PENDING");
  render(
    <AppProviders>
      <PilotNavigationProvider path="/invoices" userId={1}>
        <InvoiceLedger canManage={false} capabilities={caps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "开票申请" })).toHaveAttribute("aria-selected", "true");
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ status: "PENDING" }));
});

it("formats invoice matter and invoice record amounts with thousand separators and two decimals (UI-C08)", async () => {
  const largeMatters = [
    { ...rows[0], total_amount: "60000.00" },
    { ...rows[1], total_amount: "17280.00" },
    { ...rows[2], total_amount: null },
  ];
  const largeInvoices = [
    { id: 31, project_name: "发票项目甲", invoice_no: "INV-001", issued_on: "2026-12-01", amount: "60000.00", status: "ISSUED", version: 1, can_reverse: false, field_access: access },
    { id: 32, project_name: "发票项目乙", invoice_no: "INV-002", issued_on: "2026-12-02", amount: "17280.00", status: "ISSUED", version: 1, can_reverse: false, field_access: access },
    { id: 33, project_name: "隐藏金额项目", invoice_no: "INV-003", issued_on: "2026-12-03", amount: "99999.00", status: "ISSUED", version: 1, can_reverse: false, field_access: { ...access, amount: { read: "hidden", editable: false, exportable: false } } },
  ];
  get.mockImplementation((path: string) => {
    if (path.endsWith("/invoice-matters")) {
      return Promise.resolve({ data: { count: largeMatters.length, items: largeMatters, field_access: access }, response: new Response() });
    }
    if (path.endsWith("/settlement/invoices")) {
      return Promise.resolve({ data: { count: largeInvoices.length, items: largeInvoices, field_access: access }, response: new Response() });
    }
    return Promise.resolve({ data: { pending_amount: "338273.00", month_issued_amount: "17280.00", month_reversed_amount: "0.00", partial: false }, response: new Response() });
  });

  render(<AppProviders><InvoiceLedger canManage={false} capabilities={caps} /></AppProviders>);
  const mattersTable = await screen.findByRole("table");
  expect(await within(mattersTable).findByText("60,000.00")).toBeVisible();
  expect(within(mattersTable).getByText("17,280.00")).toBeVisible();
  expect(within(mattersTable).queryByText("60000.00")).not.toBeInTheDocument();
  expect(within(mattersTable).queryByText("17280.00")).not.toBeInTheDocument();
  expect(within(mattersTable).getByText("无权查看")).toBeVisible();

  fireEvent.click(screen.getByRole("tab", { name: "发票" }));
  expect(await screen.findByText("INV-001")).toBeVisible();
  const invoicesTable = screen.getByRole("table");
  expect(within(invoicesTable).getByText("60,000.00")).toBeVisible();
  expect(within(invoicesTable).getByText("17,280.00")).toBeVisible();
  expect(within(invoicesTable).queryByText("60000.00")).not.toBeInTheDocument();
  expect(within(invoicesTable).queryByText("17280.00")).not.toBeInTheDocument();
  expect(within(invoicesTable).queryByText("99,999.00")).not.toBeInTheDocument();
  expect(within(invoicesTable).getByText("无权限")).toBeVisible();
});
