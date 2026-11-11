import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ApiError } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { CashBalancePanel } from "./CashBalancePanel";
import { CashOverview } from "./CashOverview";
import { cashApi } from "./cashApi";

const { balance, previewOpening, confirmOpening } = vi.hoisted(() => ({ balance: vi.fn(), previewOpening: vi.fn(), confirmOpening: vi.fn() }));
vi.mock("./cashBalanceApi", () => ({ cashBalanceApi: { balance, previewOpening, confirmOpening } }));
vi.mock("@mmos/ui", async original => ({ ...await original(), DateInput: (props: Record<string, unknown>) => <input {...props} onChange={e => (props.onChange as (v: string) => void)(e.target.value)} /> }));
const access = Object.fromEntries(["opening_date", "opening_amount", "current_balance", "period_opening", "period_income", "period_expense", "period_closing", "readiness", "pending_count", "date_from", "date_to", "source_count", "source_income", "source_expense", "reason", "evidence_reference"].map(key => [key, { read: "full" as const, editable: true, exportable: true }]));
const ready = { version: 4, opening_version: 1, opening_date: "2026-11-01", opening_amount: "1000.00", current_balance: "1150.00", period_opening: "1000.00", period_income: "200.00", period_expense: "50.00", period_closing: "1150.00", readiness: "READY", pending_count: 0, date_from: "2026-11-01", date_to: "2026-11-10", currency: "CNY", can_confirm_opening: false, can_correct_opening: true, field_access: access };
beforeEach(() => { vi.resetAllMocks(); balance.mockResolvedValue(ready); });

it("does not load or expose company funds without the independent balance capability", () => {
  render(<AppProviders><CashBalancePanel /></AppProviders>);
  expect(balance).not.toHaveBeenCalled();
  expect(screen.queryByText("当前公司余额")).not.toBeInTheDocument();
});

it("loads a date range and separates global current balance from selected-period movement", async () => {
  render(<AppProviders><CashBalancePanel enabled dateFrom="2026-11-01" dateTo="2026-11-10" /></AppProviders>);
  await screen.findByText("当前公司余额");
  expect(balance).toHaveBeenCalledWith({ date_from: "2026-11-01", date_to: "2026-11-10" }, expect.any(AbortSignal));
  expect(screen.getByText("本期实际流入")).toBeVisible();
  expect(screen.getByText("本期期末余额")).toBeVisible();
  expect(screen.getByText("200.00")).toBeVisible();
});

it("shows unknown opening as unknown, and zero opening as a valid amount", async () => {
  balance.mockResolvedValue({ ...ready, opening_date: null, opening_amount: null, current_balance: null, period_opening: null, period_closing: null, readiness: "OPENING_UNCONFIRMED", can_correct_opening: false, can_confirm_opening: true });
  render(<AppProviders><CashBalancePanel enabled /></AppProviders>);
  expect(await screen.findByText("请先确认公司期初余额")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "确认期初余额" }));
  fireEvent.change(screen.getByLabelText("开账日期"), { target: { value: "2026-11-01" } });
  fireEvent.change(screen.getByLabelText("期初余额（元）"), { target: { value: "0" } });
  fireEvent.change(screen.getByLabelText("核对依据"), { target: { value: "已核对期初汇总表" } });
  previewOpening.mockResolvedValue({ ...ready, opening_amount: "0.00", opening_date: "2026-11-01", preview_token: "signed-preview", source_count: 2, source_income: "200.00", source_expense: "50.00", field_access: access });
  fireEvent.click(screen.getByRole("button", { name: "预览余额影响" }));
  await screen.findByRole("button", { name: "确认并保存" });
  expect(previewOpening).toHaveBeenCalledWith(expect.objectContaining({ opening_amount: "0", evidence_reference: "已核对期初汇总表", version: 4 }));
  fireEvent.change(screen.getByLabelText("期初余额（元）"), { target: { value: "10" } });
  expect(screen.queryByRole("button", { name: "确认并保存" })).not.toBeInTheDocument();
  expect(confirmOpening).not.toHaveBeenCalled();
});

it("revokes previously visible balances on a permission error", async () => {
  render(<AppProviders><CashBalancePanel enabled /></AppProviders>);
  await screen.findByText("200.00");
  balance.mockRejectedValue(new ApiError(403, "无权访问"));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByText("200.00")).not.toBeInTheDocument());
});

it("lets balance-only readers use the overview without querying journal facts", async () => {
  const overview = vi.spyOn(cashApi, "overview");
  const entries = vi.spyOn(cashApi, "entries");
  render(<AppProviders><CashOverview canViewBalance canViewJournal={false} balanceAccess={access} canManage={false} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("当前公司余额");
  expect(overview).not.toHaveBeenCalled();
  expect(entries).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "查看日记账" })).not.toBeInTheDocument();
});

it("retries a confirmation with the same identity after a lost response", async () => {
  render(<AppProviders><CashBalancePanel enabled /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "余额管理" }));
  fireEvent.click(await screen.findByText("更正期初余额"));
  fireEvent.change(screen.getByLabelText("核对依据"), { target: { value: "核对汇总依据" } });
  fireEvent.change(screen.getByLabelText("更正原因"), { target: { value: "期初汇总修正" } });
  previewOpening.mockResolvedValue({ ...ready, preview_token: "signed-preview", source_count: 2, source_income: "200.00", source_expense: "50.00" });
  fireEvent.click(screen.getByRole("button", { name: "预览余额影响" }));
  confirmOpening.mockRejectedValueOnce(new Error("连接中断"));
  fireEvent.click(await screen.findByRole("button", { name: "确认并保存" }));
  await screen.findByText("连接中断");
  const first = confirmOpening.mock.calls[0][0];
  expect(first).toMatchObject({ preview_token: "signed-preview", idempotency_key: expect.any(String) });
  confirmOpening.mockResolvedValue(ready);
  fireEvent.click(await screen.findByRole("button", { name: "确认并保存" }));
  await waitFor(() => expect(confirmOpening).toHaveBeenCalledTimes(2));
  expect(confirmOpening.mock.calls[1][0]).toEqual(first);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("requires a fresh preview after a stale confirmation while keeping entered evidence", async () => {
  render(<AppProviders><CashBalancePanel enabled /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "余额管理" }));
  fireEvent.click(await screen.findByText("更正期初余额"));
  fireEvent.change(screen.getByLabelText("核对依据"), { target: { value: "保留这份核对依据" } });
  fireEvent.change(screen.getByLabelText("更正原因"), { target: { value: "期初汇总修正" } });
  previewOpening.mockResolvedValue({ ...ready, preview_token: "stale", source_count: 2, source_income: "200.00", source_expense: "50.00" });
  fireEvent.click(screen.getByRole("button", { name: "预览余额影响" }));
  confirmOpening.mockRejectedValue(new ApiError(409, "资金记录已变化，请重新预览"));
  fireEvent.click(await screen.findByRole("button", { name: "确认并保存" }));
  await screen.findByText("资金记录已变化，请重新预览");
  expect(screen.queryByRole("button", { name: "确认并保存" })).not.toBeInTheDocument();
  expect(screen.getByLabelText("核对依据")).toHaveValue("保留这份核对依据");
});

it("keeps cash analysis visible when independent balance access is revoked", async () => {
  balance.mockRejectedValue(new ApiError(403, "无权访问"));
  render(<AppProviders><CashBalancePanel enabled renderLayout={(summary, trend) => <>{summary}<div>收支分析独立内容</div>{trend}</>} /></AppProviders>);
  expect(await screen.findByText("收支分析独立内容")).toBeVisible();
  await waitFor(() => expect(screen.queryByLabelText("公司总余额")).not.toBeInTheDocument());
});
