import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { legacyCapabilities, projectFixture } from "../../test/fixtures";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
import { ProjectAcceptanceFinance } from "../projects/ProjectAcceptanceFinance";
import { FinanceApprovalList } from "../finance-approvals/FinanceApprovalList";
import { financeApprovalSections } from "../finance-approvals/presentation";
import PartTimeSettlementsPage from "../part-time-settlements/PartTimeSettlementsPage";
import { PartTimeSettlementDetail } from "../part-time-settlements/PartTimeSettlementDetail";
import { projectPaymentPath } from "../part-time-settlements/paths";
import type { CostGradeStandardsOut } from "../position-costs/costGradeCenterApi";
import PositionCostsPage from "../position-costs/PositionCostsPage";
import { CashOverview } from "../operations/CashOverview";
import { fillDateInput } from "../../test/dateInput";
import { AcceptanceV2Actions } from "./AcceptanceV2";
import { BillingApplicationDetail, BillingArrangementPage } from "./BillingApplications";
import { ReceiptLedger } from "./FinanceLedgers";
import { InvoiceRecordPage } from "./FinancialRecordPage";
import { ProjectFinance } from "./ProjectFinance";
import type { Acceptance } from "./api";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
vi.mock("../operations/OperatingChart", () => ({
  OperatingChart: ({ title }: { title: string }) => <div>{title}</div>,
}));

const ok = (data: unknown) => ({ data, response: new Response() });

beforeEach(() => {
  vi.resetAllMocks();
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

it("navigates AcceptanceV2 merge group link via SPA navigate instead of full reload", () => {
  const navigate = vi.fn();
  const batch = {
    acceptance_id: 5,
    project_id: 12,
    version: 1,
    approval_group_id: 88,
    can_edit: false,
    can_submit: false,
    can_review: false,
    can_withdraw: false,
    can_retry_billing: false,
  } as Acceptance;
  render(
    <AppProviders>
      <AcceptanceV2Actions batch={batch} navigate={navigate} onChanged={vi.fn()} onDenied={vi.fn()} />
    </AppProviders>,
  );
  const link = screen.getByRole("link", { name: "查看合并组" });
  expect(link).toHaveAttribute("href", "/acceptance-groups/88");
  fireEvent.click(link);
  expect(navigate).toHaveBeenCalledWith("/acceptance-groups/88");
});

it("restores BillingArrangementPage tab, search and page on bare breadcrumb return and preserves return_to on real invoice jump", async () => {
  get.mockResolvedValue(ok({ count: 45, items: [] }));
  window.history.replaceState(null, "", "/billing-applications");
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/billing-applications" userId={1}>
        <BillingArrangementPage navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("tab", { name: "已提交申请" }));
  const search = await screen.findByRole("searchbox", { name: "搜索开票申请" });
  fireEvent.change(search, { target: { value: "客户甲" } });
  fireEvent.keyDown(search, { key: "Enter", code: "Enter" });
  await waitFor(() =>
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/annotation-projects/billing-applications",
      expect.objectContaining({ params: { query: expect.objectContaining({ search: "客户甲", offset: 0 }) } }),
    ),
  );
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() =>
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/annotation-projects/billing-applications",
      expect.objectContaining({ params: { query: expect.objectContaining({ search: "客户甲", offset: 20 }) } }),
    ),
  );
  first.unmount();

  window.history.replaceState(null, "", "/billing-applications");
  const second = render(
    <AppProviders>
      <PilotNavigationProvider path="/billing-applications" userId={1}>
        <BillingArrangementPage navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "已提交申请" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("searchbox", { name: "搜索开票申请" })).toHaveValue("客户甲");
  expect(screen.getByTitle("2")).toHaveClass("ant-pagination-item-active");
  expect(new URLSearchParams(window.location.search).get("billing_tab")).toBe("applications");
  expect(new URLSearchParams(window.location.search).get("application_search")).toBe("客户甲");
  expect(new URLSearchParams(window.location.search).get("application_page")).toBe("2");
  second.unmount();

  // BillingApplicationDetail passes return_to when jumping to 查看真实发票.
  const source = "/invoices?invoice_tab=matters&matter_search=Acme";
  window.history.replaceState(null, "", `/finance/billing-applications/9?return_to=${encodeURIComponent(source)}`);
  get.mockResolvedValue(
    ok({
      id: 9,
      version: 1,
      status: "INVOICED",
      invoice_id: 55,
      company_confirmed: true,
      company_snapshot: { short_name: "甲主体" },
      customer_name: "客户甲",
      total_amount: "100.00",
      members: [],
      application_history: [],
      field_access: fullFinanceAccess("invoice"),
    }),
  );
  const navigate = vi.fn();
  render(
    <AppProviders>
      <BillingApplicationDetail id={9} finance canManage navigate={navigate} />
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "查看真实发票" }));
  expect(navigate).toHaveBeenCalledWith(`/invoices/55?return_to=${encodeURIComponent(source)}`);
});

it("restores ReceiptLedger tab and receivable scope on bare breadcrumb return", async () => {
  const caps = {
    ...EMPTY_CAPABILITIES,
    finance_access: true,
    finance_fields: { receipt: fullFinanceAccess("receipt"), receivable: fullFinanceAccess("receivable") },
  };
  get.mockImplementation((path: string) =>
    Promise.resolve(
      ok(path.endsWith("/summary") ? { month_received_amount: "0.00", outstanding_amount: "10.00", overdue_amount: "5.00" } : { count: 45, items: [] }),
    ),
  );
  window.history.replaceState(null, "", "/receipts");
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/receipts" userId={1}>
        <ReceiptLedger canRecord={false} canViewReceipts canViewReceivables capabilities={caps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: "应收与逾期" }));
  const scope = await screen.findByRole("combobox", { name: "应收范围" });
  fireEvent.mouseDown(scope);
  fireEvent.click(await screen.findByTitle("已逾期"));
  await waitFor(() => expect(new URLSearchParams(window.location.search).get("receivable_scope")).toBe("overdue"));
  first.unmount();

  window.history.replaceState(null, "", "/receipts");
  render(
    <AppProviders>
      <PilotNavigationProvider path="/receipts" userId={1}>
        <ReceiptLedger canRecord={false} canViewReceipts canViewReceivables capabilities={caps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "应收与逾期" })).toHaveAttribute("aria-selected", "true");
  expect(new URLSearchParams(window.location.search).get("receipt_tab")).toBe("receivables");
  expect(new URLSearchParams(window.location.search).get("receivable_scope")).toBe("overdue");
});

it("routes ProjectAcceptanceFinance invoice rows with /projects/:id return_to and returns to project overview", async () => {
  const invoiceRow = {
    id: 9,
    project_id: 7,
    project_name: "总览项目",
    invoice_no: "INV-OVERVIEW",
    issued_on: "2026-11-01",
    amount: "88.00",
    status: "ISSUED",
    currency: "CNY",
    version: 1,
    allocations: [],
    can_reverse: false,
    can_record_receipt: false,
  };
  get.mockImplementation((path: string) =>
    Promise.resolve(
      ok(
        path.endsWith("/settlement-summary")
          ? { project_id: 7, invoice_status: "INVOICED", receipt_status: "UNPAID", invoiced_amount: "88.00", batches: [] }
          : path.endsWith("/invoices/{invoice_id}")
            ? invoiceRow
            : { count: 1, items: [invoiceRow] },
      ),
    ),
  );
  window.history.replaceState(null, "", "/projects/7");
  const navigate = vi.fn();
  const project = {
    ...projectFixture,
    project_id: 7,
    can_view_finance: true,
    can_view_settlement_summary: false,
    can_view_settlement_invoice: true,
    can_view_settlement_receipt: false,
  };
  const view = render(
    <AppProviders>
      <PilotNavigationProvider path="/projects/7" userId={1}>
        <ProjectAcceptanceFinance
          project={project}
          capabilities={legacyCapabilities}
          canViewAcceptance={false}
          canCreateAcceptance={false}
          navigate={navigate}
          onChanged={vi.fn()}
          onDenied={vi.fn()}
        />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  expect(navigate).toHaveBeenCalledWith("/projects/7/finance/invoices/9?return_to=%2Fprojects%2F7");
  view.unmount();

  navigate.mockReset();
  window.history.replaceState(null, "", "/projects/7/finance/invoices/9?return_to=%2Fprojects%2F7");
  render(
    <AppProviders>
      <InvoiceRecordPage id={9} projectId={7} capabilities={legacyCapabilities} navigate={navigate} />
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "返回项目详情" }));
  expect(navigate).toHaveBeenCalledWith("/projects/7");
});

it("persists ProjectFinance active tab per project on bare path and lets explicit URL win", async () => {
  const permissions = {
    can_view_settlement_summary: true,
    can_view_settlement_invoice: true,
    can_view_settlement_receipt: true,
    can_view_settlement_receivable: true,
  };
  get.mockResolvedValue(ok({ invoice_status: "UNINVOICED", receipt_status: "UNPAID", batches: [], count: 0, items: [] }));
  window.history.replaceState(null, "", "/projects/7/finance");
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/projects/7/finance" userId={1}>
        <ProjectFinance projectId={7} permissions={permissions} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: "发票" }));
  await screen.findByRole("columnheader", { name: "发票号码" });
  first.unmount();

  window.history.replaceState(null, "", "/projects/7/finance");
  const second = render(
    <AppProviders>
      <PilotNavigationProvider path="/projects/7/finance" userId={1}>
        <ProjectFinance projectId={7} permissions={permissions} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "发票" })).toHaveAttribute("aria-selected", "true");
  second.unmount();

  window.history.replaceState(null, "", "/projects/7/finance?finance_tab=receipts");
  render(
    <AppProviders>
      <PilotNavigationProvider path="/projects/7/finance" userId={1}>
        <ProjectFinance projectId={7} permissions={permissions} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "回款" })).toHaveAttribute("aria-selected", "true");
});

it("restores FinanceApprovalList filters per section on bare breadcrumb return", async () => {
  const expense = financeApprovalSections.find(item => item.type === "EXPENSE_CLAIM")!;
  const access = fullFinanceAccess("finance_approval");
  get.mockResolvedValue(ok(withFinanceFields({ count: 41, items: [], summary: {}, connection: { state: "READ_SUCCEEDED", reason: "" } }, "finance_approval")));
  window.history.replaceState(null, "", "/finance/approvals/expense-claim");
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/finance/approvals/expense-claim" userId={1}>
        <FinanceApprovalList section={expense} access={access} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  const search = await screen.findByRole("searchbox", { name: "搜索审批记录" });
  fireEvent.change(search, { target: { value: "EXP-9" } });
  fireEvent.keyDown(search, { key: "Enter", code: "Enter" });
  await waitFor(() =>
    expect(get).toHaveBeenCalledWith(
      "/api/v1/integrations/finance-approvals",
      expect.objectContaining({ params: { query: expect.objectContaining({ q: "EXP-9", approval_type: "EXPENSE_CLAIM" }) } }),
    ),
  );
  first.unmount();

  window.history.replaceState(null, "", "/finance/approvals/expense-claim");
  render(
    <AppProviders>
      <PilotNavigationProvider path="/finance/approvals/expense-claim" userId={1}>
        <FinanceApprovalList section={expense} access={access} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("searchbox", { name: "搜索审批记录" })).toHaveValue("EXP-9");
  expect(new URLSearchParams(window.location.search).get("approval_search")).toBe("EXP-9");
});

it("restores PartTimeSettlementsPage tab/filters on bare path and persists detail sub-tab with ?detail_tab=approval override", async () => {
  const fields = fullFinanceAccess("finance_approval");
  const caps = {
    ...EMPTY_CAPABILITIES,
    finance_access: true,
    finance_fields: { finance_approval: fields },
    operations: { "annotation.view_part_time_settlements_all": true },
  };
  get.mockResolvedValue(ok({ items: [], total: 0, offset: 0, limit: 20 }));
  window.history.replaceState(null, "", projectPaymentPath);
  const list1 = render(
    <AppProviders>
      <PilotNavigationProvider path={projectPaymentPath} userId={1}>
        <PartTimeSettlementsPage path={projectPaymentPath} capabilities={caps} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("tab", { name: "人员明细" }));
  const personInput = await screen.findByLabelText("搜索人员");
  fireEvent.change(personInput, { target: { value: "张三" } });
  fireEvent.keyDown(personInput, { key: "Enter", code: "Enter" });
  await waitFor(() => expect(new URLSearchParams(window.location.search).get("person_search")).toBe("张三"));
  list1.unmount();

  window.history.replaceState(null, "", projectPaymentPath);
  const list2 = render(
    <AppProviders>
      <PilotNavigationProvider path={projectPaymentPath} userId={1}>
        <PartTimeSettlementsPage path={projectPaymentPath} capabilities={caps} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "人员明细" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByLabelText("搜索人员")).toHaveValue("张三");
  list2.unmount();

  // Detail sub-tab persistence + ?detail_tab=approval override
  const detailRow = {
    id: 7,
    version: 1,
    field_access: fields,
    approval_type: "PROJECT_PAYMENT",
    conclusion: "APPROVED",
    currency: "CNY",
    read_status: "READ",
    application: { field_access: fields, payment_details: [] },
    processing: [],
    payments: [],
    payment_history: [],
    history: [],
    attachments: [],
    jobs: [],
  };
  get.mockImplementation((path: string) =>
    Promise.resolve(ok(path.endsWith("/part-time-settlement-lines") ? { items: [], total: 0 } : detailRow)),
  );
  window.history.replaceState(null, "", `${projectPaymentPath}/records/7`);
  const d1 = render(
    <AppProviders>
      <PilotNavigationProvider path={`${projectPaymentPath}/records/7`} userId={1}>
        <PartTimeSettlementDetail recordId={7} capabilities={caps} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: "银行流水" }));
  d1.unmount();

  window.history.replaceState(null, "", `${projectPaymentPath}/records/7`);
  const d2 = render(
    <AppProviders>
      <PilotNavigationProvider path={`${projectPaymentPath}/records/7`} userId={1}>
        <PartTimeSettlementDetail recordId={7} capabilities={caps} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "银行流水" })).toHaveAttribute("aria-selected", "true");
  d2.unmount();

  window.history.replaceState(null, "", `${projectPaymentPath}/records/7?detail_tab=approval`);
  render(
    <AppProviders>
      <PilotNavigationProvider path={`${projectPaymentPath}/records/7`} userId={1}>
        <PartTimeSettlementDetail recordId={7} capabilities={caps} navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "审批资料" })).toHaveAttribute("aria-selected", "true");
});

it("persists PositionCostsPage mode, list search and CostGradeRates month across unmount/remount", async () => {
  const caps = {
    ...legacyCapabilities,
    finance_fields: { position_cost: fullFinanceAccess("position_cost") },
    position_costs: { view_position_costs: true },
  };
  const standardsEndpoint = "/api/v1/payroll/cost-grade-center/standards";
  get.mockImplementation((path: string, opts?: { params?: { query?: { month?: string } } }) =>
    Promise.resolve(
      ok(
        path === standardsEndpoint
          ? {
              month: opts?.params?.query?.month ?? "2026-12",
              can_edit_rates: false, can_edit_standards: false, can_publish_reevaluation: false, can_retry_recalculation: false,
              items: [{
                label: "L1", display_name: "一级", is_grade_band: true, median_unit: "MONTHLY", persona: "", positioning: "",
                daily_rate: "100.00", hourly_rate: "12.50", rate_effective_month: "2026-12", rate_version: "v1",
                standard_effective_month: "2026-12", standard_version: "std1",
              }],
            } satisfies CostGradeStandardsOut
          : { items: [], total: 0, offset: 0, limit: 20, mode: "current", month: "2026-11" },
      ),
    ),
  );
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/position-costs" userId={1}>
        <PositionCostsPage capabilities={caps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("L1");
  const monthInput = screen.getByLabelText("适用月份");
  await waitFor(() => expect(monthInput).toHaveValue("2026-12"));
  fillDateInput(monthInput, "2027-02");
  await waitFor(() =>
    expect(get).toHaveBeenCalledWith(
      standardsEndpoint,
      expect.objectContaining({ params: { query: { month: "2027-02" } } }),
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "历史岗位标准" }));
  const historyMonth = await screen.findByLabelText("适用月份");
  expect(historyMonth).toHaveValue("2026-11");
  fireEvent.focus(historyMonth);
  fireEvent.click(historyMonth);
  fillDateInput(historyMonth, "2026-12");
  await waitFor(() => expect(historyMonth).toHaveValue("2026-11"));
  fireEvent.change(await screen.findByLabelText("搜索岗位"), { target: { value: "标注员" } });
  await waitFor(() =>
    expect(get).toHaveBeenCalledWith(
      "/api/v1/payroll/position-costs",
      expect.objectContaining({
        params: { query: expect.objectContaining({ month: "2026-11", search: "标注员" }) },
      }),
    ),
  );
  first.unmount();

  render(
    <AppProviders>
      <PilotNavigationProvider path="/position-costs" userId={1}>
        <PositionCostsPage capabilities={caps} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByLabelText("搜索岗位")).toHaveValue("标注员");
  fireEvent.click(screen.getByRole("button", { name: "返回成本级别" }));
  await waitFor(() => expect(screen.getByLabelText("适用月份")).toHaveValue("2027-02"));
  await waitFor(() =>
    expect(get).toHaveBeenLastCalledWith(
      standardsEndpoint,
      expect.objectContaining({ params: { query: { month: "2027-02" } } }),
    ),
  );
});

it("persists CashOverview date range and grain across unmount and remount", async () => {
  const overview = withFinanceFields(
    {
      income: "100.00",
      expense: "20.00",
      net: "80.00",
      count: 1,
      coverage: "recorded",
      trend: [],
      composition: [],
      payers: [],
      exclusions: [],
      computed_at: "2026-11-01T10:00:00Z",
      source_note: "",
    },
    "cash_overview",
  );
  get.mockResolvedValue(ok(overview));
  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/" userId={1}>
        <CashOverview
          cashAccess={fullFinanceAccess("cash")}
          overviewAccess={fullFinanceAccess("cash_overview")}
          canManage={false}
          navigate={vi.fn()}
        />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText("80.00");
  const startDate = screen.getByLabelText("财务开始日期");
  fireEvent.change(startDate, { target: { value: "2026-11-01" } });
  fireEvent.keyDown(startDate, { key: "Enter", code: "Enter" });
  fireEvent.blur(startDate);
  await waitFor(() =>
    expect(get).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/cash-overview",
      expect.objectContaining({ params: { query: expect.objectContaining({ date_from: "2026-11-01" }) } }),
    ),
  );
  first.unmount();

  get.mockClear();
  render(
    <AppProviders>
      <PilotNavigationProvider path="/" userId={1}>
        <CashOverview
          cashAccess={fullFinanceAccess("cash")}
          overviewAccess={fullFinanceAccess("cash_overview")}
          canManage={false}
          navigate={vi.fn()}
        />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await waitFor(() =>
    expect(get).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/cash-overview",
      expect.objectContaining({ params: { query: expect.objectContaining({ date_from: "2026-11-01" }) } }),
    ),
  );
});
