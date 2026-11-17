/** Real banking UI, synthetic transport only; no business database is used. */
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import BankingPage from "../../features/banking/BankingPage";
import { legacyCapabilities } from "../fixtures";
import { fullFinanceAccess } from "../financeFixtures";

const capabilities = {
  ...legacyCapabilities,
  finance_access: true,
  finance_fields: { ...legacyCapabilities.finance_fields, bank: fullFinanceAccess("bank") },
  operations: {
    ...legacyCapabilities.operations,
    ...Object.fromEntries([
      "view_bank_accounts", "manage_banks", "manage_bank_accounts", "import_bank_statements",
      "post_bank_statements", "match_bank_statements", "reconcile_bank_accounts",
      "cancel_bank_imports", "view_bank_sources", "manage_bank_transfers",
    ].map(code => [`annotation.${code}`, true])),
  },
};

createRoot(document.getElementById("root")!).render(
  <AppProviders><main style={{ padding: 16 }}><BankingPage capabilities={capabilities} /></main></AppProviders>,
);
