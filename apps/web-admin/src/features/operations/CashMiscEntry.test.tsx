import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fullFinanceAccess } from "../../test/financeFixtures";
import { CashJournalEditor } from "./CashJournalEditor";
import { cashApi } from "./cashApi";

vi.mock("./cashApi", () => ({ cashApi: { create: vi.fn(), targets: vi.fn(), append: vi.fn() } }));
vi.mock("@mmos/ui", async original => ({ ...await original(), DateInput: (props: Record<string, unknown>) => <input {...props} value={props.value as string ?? ""} onChange={e => (props.onChange as (value: string) => void)(e.target.value)} /> }));
const { getBankOptions } = vi.hoisted(() => ({ getBankOptions: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: getBankOptions } }));
beforeEach(() => { vi.resetAllMocks(); getBankOptions.mockResolvedValue({ data: { items: [{ id: 1, name: "测试账户", status: "ACTIVE", field_access: fullFinanceAccess("bank") }], count: 1, field_access: fullFinanceAccess("bank") }, response: new Response() }); });

it("records evidenced other income without requiring an invoice or allocation permission", async () => {
  vi.mocked(cashApi.create).mockResolvedValue({} as never);
  render(<AppProviders><CashJournalEditor open direction="income" canManage canAllocate={false} fieldAccess={fullFinanceAccess("cash")} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("实际收付日期"), { target: { value: "2026-11-10" } });
  fireEvent.change(screen.getByLabelText("摘要"), { target: { value: "利息到账" } });
  fireEvent.change(screen.getByLabelText("付款人"), { target: { value: "银行" } });
  fireEvent.change(screen.getByLabelText("本次实际收入（CNY）"), { target: { value: "12.34" } });
  fireEvent.change(screen.getByLabelText("收付依据"), { target: { value: "回单已核实" } });
  await waitFor(() => expect(screen.getByLabelText("银行账户")).not.toBeDisabled()); fireEvent.mouseDown(screen.getByLabelText("银行账户")); fireEvent.click(await screen.findByText(/测试账户/)); fireEvent.click(screen.getByRole("button", { name: "保存日记账" }));
  await waitFor(() => expect(cashApi.create).toHaveBeenCalledWith(expect.objectContaining({ income: "12.34", purpose: "OTHER_INCOME", evidence_reference: "回单已核实", allocations: [] })));
  expect(cashApi.targets).not.toHaveBeenCalled();
});

it("does not save miscellaneous cash without evidence", async () => {
  render(<AppProviders><CashJournalEditor open direction="expense" canManage canAllocate={false} fieldAccess={fullFinanceAccess("cash")} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("实际收付日期"), { target: { value: "2026-11-10" } });
  fireEvent.change(screen.getByLabelText("摘要"), { target: { value: "手续费" } });
  fireEvent.change(screen.getByLabelText("收款人"), { target: { value: "银行" } });
  fireEvent.change(screen.getByLabelText("本次实际支出（CNY）"), { target: { value: "1.00" } });
  await waitFor(() => expect(screen.getByLabelText("银行账户")).not.toBeDisabled()); fireEvent.mouseDown(screen.getByLabelText("银行账户")); fireEvent.click(await screen.findByText(/测试账户/)); fireEvent.click(screen.getByRole("button", { name: "保存日记账" }));
  expect(await screen.findByText("请填写实际收付依据")).toBeInTheDocument();
  expect(cashApi.create).not.toHaveBeenCalled();
});
