import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { fillDateInput } from "../../test/dateInput";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectFinance } from "./ProjectFinance";
import { FinanceEditor } from "./FinanceEditor";
import { projectFixture } from "../../test/fixtures";
const permissions = { ...projectFixture, can_view_settlement_summary: true, can_view_settlement_invoice: true, can_view_settlement_receipt: true, can_view_settlement_receivable: true };
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("settlement-summary") ? { can_view_finance: true, invoice_status: "UNINVOICED", receipt_status: "UNPAID", batches: [], invoiced_amount: "345.67" } : { count: 0, items: [] })));
  post.mockResolvedValue(ok({}));
});
it("loads summary only initially and fixes every ledger query to the current project", async () => {
  render(<ProjectFinance projectId={7} permissions={permissions} />);
  await screen.findByText("345.67");
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith(expect.stringContaining("settlement-summary"), expect.objectContaining({ params: { path: { project_id: 7 } } }));
  for (const [label, endpoint] of [["开票台账", "invoices"], ["应收明细", "receivables"], ["收款台账", "receipts"]]) {
    fireEvent.click(screen.getByRole("tab", { name: label }));
    await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining(`/settlement/${endpoint}`), expect.objectContaining({ params: { query: expect.objectContaining({ project_id: 7 }) } })));
  }
  expect(get.mock.calls.some(([path]) => path.endsWith("/projects"))).toBe(false);
});
it("locks receipt project and submits that project without requesting the project selector", async () => {
  render(<FinanceEditor kind="receipt" projectId={7} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByText("登记收款"));
  expect(screen.getByLabelText("项目")).toHaveAttribute("readonly");
  expect(screen.getByLabelText("项目")).toHaveValue("7");
  fireEvent.change(screen.getByLabelText("收款流水号"), { target: { value: "R7" } });
  fillDateInput(screen.getByLabelText("收款日期"), "2026-09-30");
  fireEvent.change(screen.getByLabelText("收款金额（CNY）"), { target: { value: "10.00" } });
  fireEvent.change(screen.getByLabelText("凭证链接"), { target: { value: "https://example.com/proof" } });
  fireEvent.click(screen.getByRole("button", { name: "保 存" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/receipts"), expect.objectContaining({ body: expect.objectContaining({ project_id: 7 }) })));
  expect(get).not.toHaveBeenCalled();
});
it("clears summary and propagates a denied ledger request", async () => {
  const denied = vi.fn();
  render(<ProjectFinance projectId={7} permissions={permissions} onDenied={denied} />);
  await screen.findByText("345.67");
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole("tab", { name: "开票台账" }));
  await waitFor(() => expect(denied).toHaveBeenCalled());
  expect(screen.queryByText("345.67")).not.toBeInTheDocument();
});

it("locks invoice project for both allocation candidates and the submitted invoice", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ id: 20, sequence: 1, title: "首批", available_amount: "10.00" }] }));
  render(<FinanceEditor kind="invoice" projectId={7} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(screen.getByText("登记发票"));
  expect(screen.getByLabelText("项目")).toHaveAttribute("readonly");
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "INV7" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-09-30");
  fireEvent.change(screen.getByLabelText("发票金额（CNY）"), { target: { value: "10.00" } });
  fireEvent.change(screen.getByLabelText("凭证链接"), { target: { value: "https://example.com/proof" } });
  fireEvent.click(screen.getByText("添加分配"));
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "验收批次" }));
  fireEvent.click(await screen.findByText("第 1 批 · 首批 · CNY 10.00"));
  fireEvent.change(screen.getByLabelText("本次分配金额（CNY）"), { target: { value: "10.00" } });
  fillDateInput(screen.getByLabelText("到期日"), "2026-10-31");
  fireEvent.click(screen.getByRole("button", { name: "保 存" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/invoices"), expect.objectContaining({ body: expect.objectContaining({ project_id: 7, allocations: [{ batch_id: 20, amount: "10.00", due_date: "2026-10-31" }] }) })));
  expect(get).toHaveBeenCalledWith(expect.stringContaining("/invoice-options"), expect.objectContaining({ params: { query: expect.objectContaining({ project_id: 7 }) } }));
});

it("keeps the selected ledger while loading another project", async () => {
  const { rerender } = render(<ProjectFinance projectId={7} permissions={permissions} />);
  await screen.findByText("345.67");
  fireEvent.click(screen.getByRole("tab", { name: "收款台账" }));
  await screen.findByRole("columnheader", { name: "流水号" });
  rerender(<ProjectFinance projectId={8} permissions={permissions} />);
  await screen.findByRole("columnheader", { name: "流水号" });
  expect(screen.getByRole("tab", { name: "收款台账" })).toHaveAttribute("aria-selected", "true");
});
it("preserves finance-only ledger access without offering a quotation-protected adjustment probe", async () => {
  render(<ProjectFinance projectId={7} permissions={{ ...permissions, can_view_settlement_summary: false, can_view_settlement_receivable: false, can_view_settlement_receipt: false }} />);
  await screen.findByRole("columnheader", { name: "发票号码" });
  expect(screen.queryByRole("tab", { name: "报价财务差额" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.includes("quotation"))).toBe(false);
});
it("keeps a summary-only difference notice informative without an unauthorized action", async () => {
  get.mockResolvedValue(ok({ invoice_status: "ADJUSTMENT_PENDING", receipt_status: "ADJUSTMENT_PENDING", quotation_adjustment_pending: true, batches: [] }));
  render(<ProjectFinance projectId={7} permissions={{ ...permissions, can_view_settlement_invoice: false, can_view_settlement_receipt: false, can_view_settlement_receivable: false }} />);
  expect(await screen.findByText(/报价调整有未处理差额/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "查看财务差额" })).not.toBeInTheDocument();
});
