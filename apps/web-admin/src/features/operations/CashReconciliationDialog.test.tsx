import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fullFinanceAccess } from "../../test/financeFixtures";
import { CashReconciliationDialog } from "./CashReconciliationDialog";
import { cashAdjustmentsApi } from "./cashAdjustmentsApi";

vi.mock("./cashAdjustmentsApi", () => ({ cashAdjustmentsApi: { reconciliations: vi.fn() } }));
vi.mock("@mmos/ui", async original => ({ ...await original(), DateInput: (props: Record<string, unknown>) => <input {...props} value={props.value as string ?? ""} onChange={e => (props.onChange as (value: string) => void)(e.target.value)} /> }));
const row = { id: 1, as_of_date: "2026-11-10", actual_balance: "1100.00", system_balance: "1150.00", difference: "-50.00", book_version: 1, current_book_version: 1, is_stale: false, actor_name: "财务", reason: "核对实际余额", evidence_reference: "汇总凭证", created_at: "2026-11-10T01:00:00Z", field_access: fullFinanceAccess("cash_balance") };
beforeEach(() => { vi.resetAllMocks(); vi.mocked(cashAdjustmentsApi.reconciliations).mockResolvedValue({ items: [], total: 0, field_access: fullFinanceAccess("cash_balance") }); });

it("shows legacy differences without a write form", async () => {
  vi.mocked(cashAdjustmentsApi.reconciliations).mockResolvedValue({ items: [row], total: 1, field_access: fullFinanceAccess("cash_balance") });
  render(<AppProviders><CashReconciliationDialog onClose={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("-50.00")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存核对记录" })).not.toBeInTheDocument();
});

it("marks a once-matching reconciliation stale after the cash revision changes", async () => {
  vi.mocked(cashAdjustmentsApi.reconciliations).mockResolvedValue({ items: [{ ...row, difference: "0.00", is_stale: true, current_book_version: 2 }], total: 1, field_access: fullFinanceAccess("cash_balance") });
  render(<AppProviders><CashReconciliationDialog onClose={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("资金已变化，需重核")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存核对记录" })).not.toBeInTheDocument();
});
