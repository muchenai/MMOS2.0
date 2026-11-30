import { expect, it } from "vitest";
import { legacyCapabilities } from "../../test/fixtures";
import type { Capabilities } from "../projects/api";
import { canViewFinanceHome } from "./access";

// This rule decides whether the workbench shows its 财务首页 tab.
const granular = (operations: Record<string, boolean>, extra: Partial<Capabilities> = {}): Capabilities => ({
  ...legacyCapabilities, permissions_mode: "GRANULAR", can_view_projects: false, finance_access: true, operations, ...extra,
});

it.each<Record<string, boolean>>([
  { "annotation.view_cash_journal": true },
  { "annotation.view_bank_accounts": true },
  { "annotation.view_project": true, "annotation.view_settlement_invoice": true },
  { "annotation.view_project": true, "annotation.view_settlement_receipt": true },
  { "annotation.view_project": true, "annotation.view_settlement_receivable": true },
  { "integration.view_finance_approval": true },
])("offers the finance home to a reader of any summarised ledger %j", operations => {
  expect(canViewFinanceHome(granular(operations))).toBe(true);
  expect(canViewFinanceHome(granular(operations, { finance_access: false }))).toBe(false);
});

it.each<Record<string, boolean>>([
  { "annotation.view_settlement_invoice": true, "annotation.view_settlement_receivable": true },
  { "annotation.manage_cash_journal": true, "annotation.view_customers": true },
  { "annotation.view_cash_balance": true },
])("keeps the finance home hidden without a summarised ledger it can list %j", operations => {
  expect(canViewFinanceHome(granular(operations, { contracts: { view: true } }))).toBe(false);
});
