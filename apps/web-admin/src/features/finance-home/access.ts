import { financeAllowed } from "../../shared/finance/fieldAccess";
import { canViewFinanceApprovals } from "../finance-approvals/access";
import type { Capabilities } from "../projects/api";
import { hasBusinessAccess } from "../projects/permissions";

/** Each home block follows the menu rule of the ledger it summarises. */
export function financeHomeAccess(capabilities: Capabilities) {
  const finance = financeAllowed(capabilities);
  const operation = (code: string) => finance && capabilities.operations?.[code] === true;
  const ledger = (code: string) => finance && hasBusinessAccess(capabilities, "annotation.view_project") && hasBusinessAccess(capabilities, code);
  return {
    journal: operation("annotation.view_cash_journal"),
    // Balances only appear inside the journal analysis, so they never open the home alone.
    balance: operation("annotation.view_cash_balance"),
    banks: operation("annotation.view_bank_accounts"),
    invoices: ledger("annotation.view_settlement_invoice"),
    receipts: ledger("annotation.view_settlement_receipt"),
    receivables: ledger("annotation.view_settlement_receivable"),
    approvals: canViewFinanceApprovals(capabilities),
  };
}

export const canViewFinanceHome = (capabilities: Capabilities) => {
  const access = financeHomeAccess(capabilities);
  return access.journal || access.banks || access.invoices || access.receipts || access.receivables || access.approvals;
};
