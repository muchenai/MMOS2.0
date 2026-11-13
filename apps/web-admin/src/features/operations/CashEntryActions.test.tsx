import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fullFinanceAccess } from "../../test/financeFixtures";
import { CashEntryActions } from "./CashEntryActions";
import { cashAdjustmentsApi } from "./cashAdjustmentsApi";
import type { CashEntry } from "./cashApi";

vi.mock("./cashAdjustmentsApi", () => ({ cashAdjustmentsApi: { refund: vi.fn(), correct: vi.fn(), previewReview: vi.fn(), confirmReview: vi.fn() } }));
vi.mock("@mmos/ui", async original => ({ ...await original(), DateInput: (props: Record<string, unknown>) => <input {...props} value={props.value as string ?? ""} onChange={e => (props.onChange as (value: string) => void)(e.target.value)} /> }));
const entry = { id: 8, version: 3, income: "0.00", expense: "100.00", business_date: "2026-11-01", summary: "实际发放借款", payer: "员工甲", purpose: "EMPLOYEE_LOAN", refundable_amount: "100.00", repayable_amount: "100.00", inclusion_state: "POSTED", can_correct: true, can_refund: true, can_repay: true, can_review_history: false, field_access: fullFinanceAccess("cash"), allocations: [] } as unknown as CashEntry;
const { getBankOptions } = vi.hoisted(() => ({ getBankOptions: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: getBankOptions } }));
beforeEach(() => { vi.resetAllMocks(); getBankOptions.mockResolvedValue({ data: { items: [{ id: 1, name: "测试账户", status: "ACTIVE", field_access: fullFinanceAccess("bank") }], count: 1, field_access: fullFinanceAccess("bank") }, response: new Response() }); });

it("only offers audited void for an original-linked return, preserving its source chain", async () => {
  render(<AppProviders><CashEntryActions entry={{ ...entry, source_kind: "ACTUAL_RETURN", original_entry_id: 4 }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "更正流水" }));
  expect(await screen.findByText("冲销后，请从原流水重新登记正确的退款或归还。" )).toBeInTheDocument();
  expect(screen.queryByLabelText("处理方式")).not.toBeInTheDocument();
});

it("does not offer money-changing actions without server capabilities", () => {
  render(<AppProviders><CashEntryActions entry={{ ...entry, can_correct: false, can_refund: false, can_repay: false }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("records loan repayment as a separately dated actual cash action", async () => {
  vi.mocked(cashAdjustmentsApi.refund).mockResolvedValue(entry);
  const changed = vi.fn();
  render(<AppProviders><CashEntryActions entry={entry} onChanged={changed} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "登记借款归还" }));
  fireEvent.change(screen.getByLabelText("实际收付日期"), { target: { value: "2026-11-10" } });
  fireEvent.change(screen.getByLabelText("实际金额（元）"), { target: { value: "40" } });
  fireEvent.change(screen.getByLabelText("摘要"), { target: { value: "归还借款" } });
  fireEvent.change(screen.getByLabelText("处理原因"), { target: { value: "员工实际归还" } });
  fireEvent.change(screen.getByLabelText("收付依据"), { target: { value: "到账回单" } });
  await waitFor(() => expect(screen.getByLabelText("银行账户")).not.toBeDisabled()); fireEvent.mouseDown(screen.getByLabelText("银行账户")); fireEvent.click(await screen.findByText(/测试账户/)); fireEvent.click(screen.getByRole("button", { name: "确认实际收付" }));
  await waitFor(() => expect(cashAdjustmentsApi.refund).toHaveBeenCalledWith(8, expect.objectContaining({ version: 3, kind: "LOAN_REPAYMENT", amount: "40", business_date: "2026-11-10", evidence_reference: "到账回单" })));
  expect(changed).toHaveBeenCalledTimes(1);
});

it("requires an explicit original approval allocation for a payment refund", async () => {
  vi.mocked(cashAdjustmentsApi.refund).mockResolvedValue(entry);
  const original = { ...entry, allocations: [{ id: "00000000-0000-4000-8000-000000000001", amount: "100.00", finance_approval_id: 11, business: { label: "对公付款申请" } }] } as unknown as CashEntry;
  render(<AppProviders><CashEntryActions entry={original} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "登记实际退款" }));
  fireEvent.change(screen.getByLabelText("实际收付日期"), { target: { value: "2026-11-10" } });
  fireEvent.change(screen.getByLabelText("实际金额（元）"), { target: { value: "30" } });
  fireEvent.change(screen.getByLabelText("摘要"), { target: { value: "收回退款" } });
  fireEvent.change(screen.getByLabelText("处理原因"), { target: { value: "供应商退回部分款项" } });
  fireEvent.change(screen.getByLabelText("收付依据"), { target: { value: "退款到账回单" } });
  fireEvent.change(screen.getByLabelText("退款分配金额（元）"), { target: { value: "30" } });
  await waitFor(() => expect(screen.getByLabelText("银行账户")).not.toBeDisabled()); fireEvent.mouseDown(screen.getByLabelText("银行账户")); fireEvent.click(await screen.findByText(/测试账户/)); fireEvent.click(screen.getByRole("button", { name: "确认实际收付" }));
  await waitFor(() => expect(cashAdjustmentsApi.refund).toHaveBeenCalledWith(8, expect.objectContaining({ return_allocations: [{ original_allocation_id: "00000000-0000-4000-8000-000000000001", amount: "30" }] })));
});

it("requires historical review preview and invalidates it on decision edits", async () => {
  vi.mocked(cashAdjustmentsApi.previewReview).mockResolvedValue({ version: 3, decision: "POSTED", reason: "已核对", evidence_reference: "依据", preview_token: "signed", impact: "-100.00", detected_source_effects: [], field_access: fullFinanceAccess("cash") } as never);
  render(<AppProviders><CashEntryActions entry={{ ...entry, can_correct: false, can_refund: false, can_repay: false, can_review_history: true }} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "核对历史流水" }));
  fireEvent.change(screen.getByLabelText("核对说明"), { target: { value: "已核对实际支出" } });
  fireEvent.change(screen.getByLabelText("核对依据"), { target: { value: "历史回单" } });
  fireEvent.click(screen.getByRole("button", { name: "预览核对结果" }));
  await screen.findByRole("button", { name: "确认核对结果" });
  fireEvent.change(screen.getByLabelText("核对依据"), { target: { value: "修正依据" } });
  expect(screen.queryByRole("button", { name: "确认核对结果" })).not.toBeInTheDocument();
  expect(cashAdjustmentsApi.confirmReview).not.toHaveBeenCalled();
});

it("voids a mistaken fact with evidence, without calling actual refund", async () => {
  vi.mocked(cashAdjustmentsApi.correct).mockResolvedValue(entry);
  render(<AppProviders><CashEntryActions entry={entry} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "更正流水" }));
  fireEvent.change(screen.getByLabelText("更正原因"), { target: { value: "重复录入" } });
  fireEvent.change(screen.getByLabelText("更正依据"), { target: { value: "核对原始流水" } });
  fireEvent.click(screen.getByRole("button", { name: "确认更正" }));
  await waitFor(() => expect(cashAdjustmentsApi.correct).toHaveBeenCalledWith(8, expect.objectContaining({ version: 3, reason: "重复录入", replacement: null, evidence_reference: "核对原始流水" })));
  expect(cashAdjustmentsApi.refund).not.toHaveBeenCalled();
});

it("keeps the opened record version when a background refresh changes the row", async () => {
  vi.mocked(cashAdjustmentsApi.correct).mockResolvedValue(entry);
  const props = { onChanged: vi.fn(), onDenied: vi.fn() };
  const view = render(<AppProviders><CashEntryActions entry={entry} {...props} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "更正流水" }));
  fireEvent.change(screen.getByLabelText("更正原因"), { target: { value: "重复录入" } });
  fireEvent.change(screen.getByLabelText("更正依据"), { target: { value: "原始流水" } });
  view.rerender(<AppProviders><CashEntryActions entry={{ ...entry, version: 4 }} {...props} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "确认更正" }));
  await waitFor(() => expect(cashAdjustmentsApi.correct).toHaveBeenCalledWith(8, expect.objectContaining({ version: 3 })));
});
