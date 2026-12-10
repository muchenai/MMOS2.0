import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { CashOverview } from "./CashOverview";
import { CashJournalEditor } from "./CashJournalEditor";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
vi.mock("./OperatingChart", () => ({ OperatingChart: ({ title, onSelect }: { title: string; onSelect?: (name: string, index: number) => void }) => <button disabled={!onSelect} onClick={() => onSelect?.(title === "支出业务构成" ? "工资" : "2026-10-01", 0)}>{title}</button> }));
const ok = (data: unknown) => ({ data: withFinanceFields(data, "cash_overview"), response: new Response() });
const overview = { income: "1000.10", expense: "200.05", net: "800.05", count: 2, coverage: "recorded", trend: [{ period: "2026-10-01", income: "1000.10", expense: "200.05", net: "800.05" }], composition: [{ category: "工资", amount: "100.00" }, { category: "未关联支出", amount: "100.05" }], payers: [{ payer: "甲", label: "甲", amount: "1000.10" }], exclusions: [], computed_at: "2026-10-26T10:00:00Z", source_note: "不自动导入旧回款记录" };
const entry = { can_manage_transfer: false, can_correct: false, can_refund: false, can_repay: false, can_review_history: false, id: 1, version: 2, source_kind: "MANUAL", business_date: "2026-10-01", payer: "甲", summary: "测试流水", income: "0.00", expense: "200.05", is_opening: false, remarks: "原备注", status: "ACTIVE" as const, allocations: [{ id: "00000000-0000-4000-8000-000000000001", category: "工资", object_key: "工资/1", amount: "100.00" }], created_at: "2026-10-01T00:00:00Z", updated_at: "2026-10-01T00:00:00Z", allocation_status: "partial", selected_category_amount: null, allocated_amount: "100.00", unallocated_amount: "100.05", balance: null, balance_status: "OPENING_UNCONFIRMED", history: [] };

beforeEach(() => { vi.clearAllMocks(); get.mockImplementation(async (path: string) => ok(path.endsWith("cash-overview") ? overview : { items: [entry], total: 1 })); });

it.each(['income', 'expense', 'status', 'is_opening'])('preserves aggregates without forbidden initial details or drills when cash %s is hidden', async key => {
  render(<CashOverview cashAccess={{ ...fullFinanceAccess('cash'), [key]: { read: 'hidden', editable: false, exportable: false } }} overviewAccess={fullFinanceAccess('cash_overview')} canManage={false} navigate={vi.fn()} />);
  expect(await screen.findByText('800.05')).toBeVisible();
  expect(get.mock.calls.filter(([path]) => path.endsWith('cash-journal'))).toHaveLength(0);
  for (const name of [/实际收入/, /实际支出/, /收支净额/, '实际收支趋势', '支出业务构成', '付款人收入排行']) {
    const button = screen.getByRole('button', { name });
    expect(button).toBeDisabled(); fireEvent.click(button);
  }
  expect(get.mock.calls.filter(([path]) => path.endsWith('cash-journal'))).toHaveLength(0);
});
it.each(['business_date', 'payer', 'category', 'allocation_amount'])('intersects the exact cash %s query prerequisites for chart drills and controls', async key => {
  const denied = { read: 'hidden' as const, editable: false, exportable: false };
  render(<CashOverview cashAccess={{ ...fullFinanceAccess('cash'), [key]: denied }} overviewAccess={fullFinanceAccess('cash_overview')} canManage={false} navigate={vi.fn()} />);
  await screen.findByText('800.05');
  expect(screen.getByRole('button', { name: /收支净额/ })).toBeEnabled();
  const title = key === 'business_date' ? '实际收支趋势' : key === 'payer' ? '付款人收入排行' : '支出业务构成';
  expect(screen.getByRole('button', { name: title })).toBeDisabled();
  if (key === 'business_date') { expect(screen.queryByLabelText('财务开始日期')).not.toBeInTheDocument(); expect(get.mock.calls[0][1].params.query.date_from).toBeUndefined(); }
  if (key === 'payer') expect(screen.queryByRole('searchbox', { name: '筛选收付款方' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /收支净额/ }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining('cash-journal'), expect.objectContaining({ params: { query: expect.objectContaining({ direction: 'net', effective_only: true }) } })));
});
it('requires full overview dimension decisions for filter and drill actions', async () => {
  const access = { ...fullFinanceAccess('cash_overview'), payer: { read: 'masked' as const, editable: false, exportable: false }, period: { read: 'hidden' as const, editable: false, exportable: false } };
  get.mockImplementation(async path => ({ data: path.endsWith('cash-overview') ? { ...overview, field_access: access, trend: [], composition: [], payers: [] } : { items: [], total: 0 }, response: new Response() }));
  render(<CashOverview cashAccess={fullFinanceAccess('cash')} overviewAccess={access} canManage={false} navigate={vi.fn()} />);
  await screen.findByText('800.05');
  expect(screen.queryByRole('searchbox', { name: '筛选收付款方' })).not.toBeInTheDocument();
  expect(screen.queryByLabelText('财务开始日期')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '付款人收入排行' })).toBeDisabled();
});

it("shows real cash values and drills net to both directions while preserving date/payer filters", async () => {
  render(<CashOverview cashAccess={fullFinanceAccess("cash")} overviewAccess={fullFinanceAccess("cash_overview")} canManage={false} navigate={vi.fn()} />);
  expect(await screen.findByText("800.05")).toBeInTheDocument();
  expect(screen.queryByText("新增流水")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /收支净额/ }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("cash-journal"), expect.objectContaining({ params: { query: expect.objectContaining({ direction: "net", effective_only: true }) } })));
  expect(await screen.findByRole("dialog", { name: /收支净额明细/ })).toBeInTheDocument();
});

it("category drilldown explains allocation amount versus the whole entry", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("cash-overview") ? overview : { items: [{ ...entry, selected_category_amount: "100.00" }], total: 1 }));
  render(<CashOverview cashAccess={fullFinanceAccess("cash")} overviewAccess={fullFinanceAccess("cash_overview")} canManage={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "支出业务构成" }));
  const drawer = await screen.findByRole("dialog", { name: "工资明细" });
  expect(await within(drawer).findByRole("columnheader", { name: "所选分类分配金额" })).toBeVisible();
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("cash-journal"), expect.objectContaining({ params: { query: expect.objectContaining({ category: "工资", direction: "expense" }) } })));
});

it("opens the journal on the analysed period from both journal entry points", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("cash-overview") ? { ...overview, exclusions: [{ reason: "pending_review" }] } : { items: [], total: 0 }));
  const navigate = vi.fn();
  render(<CashOverview cashAccess={fullFinanceAccess("cash")} overviewAccess={fullFinanceAccess("cash_overview")} canManage={false} navigate={navigate} />);
  await screen.findByText("800.05");
  fireEvent.click(screen.getByRole("button", { name: "查看日记账" }));
  expect(navigate).toHaveBeenLastCalledWith("/workbench/cash");
  fireEvent.change(screen.getByLabelText("财务开始日期"), { target: { value: "2026-11-01" } });
  fireEvent.keyDown(screen.getByLabelText("财务开始日期"), { key: "Enter", code: "Enter" });
  fireEvent.blur(screen.getByLabelText("财务开始日期"));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("cash-overview"), expect.objectContaining({ params: { query: expect.objectContaining({ date_from: "2026-11-01" }) } })));
  fireEvent.click(screen.getByRole("button", { name: "查看日记账" }));
  expect(navigate).toHaveBeenLastCalledWith("/workbench/cash?from=2026-11-01");
  fireEvent.click(await screen.findByRole("button", { name: "查看原始日记账" }));
  expect(navigate).toHaveBeenLastCalledWith("/workbench/cash?from=2026-11-01");
});

it("does not offer editing when finance permission is read only", () => {
  render(<CashJournalEditor open canManage={false} entry={entry} onClose={vi.fn()} onSaved={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "保存日记账" })).not.toBeInTheDocument();
});

it("keeps the last successful total on a read failure and clears it on permission loss", async () => {
  render(<CashOverview cashAccess={fullFinanceAccess("cash")} overviewAccess={fullFinanceAccess("cash_overview")} canManage={false} navigate={vi.fn()} />);
  await screen.findByText("800.05");
  get.mockImplementation(async (path: string) => path.endsWith("cash-overview") ? { error: { detail: "暂时失败" }, response: new Response(null, { status: 503 }) } : ok({ items: [], total: 0 }));
  fireEvent.click(screen.getByRole("button", { name: "刷新财务数据" }));
  await screen.findByText("暂时失败");
  expect(screen.getByText("800.05")).toBeInTheDocument();
  get.mockResolvedValue({ error: { detail: "无权访问" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole("button", { name: "刷新财务数据" }));
  await screen.findByText("无权访问");
  expect(screen.queryByText("800.05")).not.toBeInTheDocument();
});

it("keeps an existing journal entry immutable in the append form", async () => {
  get.mockResolvedValue(ok({ items: [], total: 0 }));
  render(<CashJournalEditor open canManage entry={{ ...entry, allocated_amount: "100.00", unallocated_amount: "100.05", balance: null, balance_status: "OPENING_UNCONFIRMED" }} onClose={vi.fn()} onSaved={vi.fn()} />);
  expect(await screen.findByRole("button", { name: "保存追加关联" })).toBeInTheDocument();
  expect(screen.queryByLabelText("摘要")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("实际收付日期")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "作废" })).not.toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
});

it("translates approval category enums to Chinese labels while drilling with raw enum code", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("cash-overview")
    ? { ...overview, composition: [{ category: "LOAN_REQUEST", amount: "120.00" }, { category: "PROJECT_PAYMENT", amount: "80.05" }] }
    : { items: [{ ...entry, selected_category_amount: "120.00" }], total: 1 }));
  render(<CashOverview cashAccess={fullFinanceAccess("cash")} overviewAccess={fullFinanceAccess("cash_overview")} canManage={false} navigate={vi.fn()} />);
  const loanLegend = await screen.findByRole("button", { name: /借款/ });
  expect(loanLegend).toBeVisible();
  expect(screen.queryByText("LOAN_REQUEST")).not.toBeInTheDocument();
  fireEvent.click(loanLegend);
  expect(await screen.findByRole("dialog", { name: "借款明细" })).toBeInTheDocument();
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("cash-journal"), expect.objectContaining({ params: { query: expect.objectContaining({ category: "LOAN_REQUEST", direction: "expense" }) } })));
});

it("keeps custom period selected and blocks inverted dates locally without issuing an overview request", async () => {
  render(<CashOverview cashAccess={fullFinanceAccess("cash")} overviewAccess={fullFinanceAccess("cash_overview")} canManage={false} navigate={vi.fn()} />);
  await screen.findByText("800.05");
  const initialCalls = get.mock.calls.filter(([path]) => String(path).endsWith("cash-overview")).length;
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "统计期间" }));
  fireEvent.click(await screen.findByText("自定义日期", { selector: ".ant-select-item-option-content" }));
  expect(screen.getByRole("combobox", { name: "统计期间" }).closest(".ant-select")).toHaveTextContent("自定义日期");
  fireEvent.change(screen.getByLabelText("财务开始日期"), { target: { value: "2026-12-31" } });
  fireEvent.keyDown(screen.getByLabelText("财务开始日期"), { key: "Enter", code: "Enter" });
  fireEvent.blur(screen.getByLabelText("财务开始日期"));
  await waitFor(() => expect(get.mock.calls.filter(([path]) => String(path).endsWith("cash-overview")).length).toBe(initialCalls + 1));
  fireEvent.change(screen.getByLabelText("财务结束日期"), { target: { value: "2026-01-01" } });
  fireEvent.keyDown(screen.getByLabelText("财务结束日期"), { key: "Enter", code: "Enter" });
  fireEvent.blur(screen.getByLabelText("财务结束日期"));
  expect(await screen.findByText("开始日期不能晚于结束日期")).toBeVisible();
  expect(get.mock.calls.filter(([path]) => String(path).endsWith("cash-overview")).length).toBe(initialCalls + 1);
});

it("safely formats empty computed_at without rendering Invalid Date", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("cash-overview") ? { ...overview, computed_at: null } : { items: [], total: 0 }));
  render(<CashOverview cashAccess={fullFinanceAccess("cash")} overviewAccess={fullFinanceAccess("cash_overview")} canManage={false} navigate={vi.fn()} />);
  expect(await screen.findByText(/更新于 —/)).toBeVisible();
  expect(screen.queryByText(/Invalid Date/)).not.toBeInTheDocument();
});
