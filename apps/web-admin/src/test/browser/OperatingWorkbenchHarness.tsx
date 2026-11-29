/** Browser-test entry only. Production routes never import this harness. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import OperationsWorkbench from "../../features/operations/OperationsWorkbench";
import { FinanceHomePage } from "../../features/finance-home/FinanceHomePage";
import { legacyCapabilities } from "../fixtures";
import { fullFinanceAccess } from "../financeFixtures";

// ?finance_home=1 stands for a journal-maintaining finance account that may open /finance.
const financeHomeCapabilities = {
  ...legacyCapabilities,
  finance_access: true,
  finance_fields: { ...legacyCapabilities.finance_fields, cash: fullFinanceAccess("cash"), cash_overview: fullFinanceAccess("cash_overview") },
  operations: { ...legacyCapabilities.operations, "annotation.view_cash_journal": true, "annotation.manage_cash_journal": true, "annotation.allocate_cash_entry": true },
};

export function BrowserHarness() {
  const [path, setPath] = useState(() => new URLSearchParams(window.location.search).get("path") || "/");
  const [canViewFinanceHome] = useState(() => new URLSearchParams(window.location.search).get("finance_home") === "1");
  const navigate = (url: string, options?: { replace?: boolean }) => {
    window.history[options?.replace ? "replaceState" : "pushState"](null, "", url);
    setPath(new URL(url, window.location.origin).pathname);
  };
  const page = path === "/finance" && canViewFinanceHome
    ? <FinanceHomePage capabilities={financeHomeCapabilities} navigate={navigate} />
    : <OperationsWorkbench path={path} navigate={navigate} canViewFinanceHome={canViewFinanceHome} />;
  return <AppProviders><div className="erp-shell ant-layout"><div className="erp-atmosphere" aria-hidden="true" /><div className="erp-main ant-layout"><main className="erp-content" style={{ margin: 0, padding: 16, minWidth: 0, minHeight: "100vh" }}>{page}</main></div></div></AppProviders>;
}

createRoot(document.getElementById("root")!).render(<BrowserHarness />);
