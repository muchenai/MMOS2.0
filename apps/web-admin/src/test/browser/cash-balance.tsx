import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { CashOverview } from "../../features/operations/CashOverview";
import { CashJournalPage } from "../../features/operations/CashJournalPage";
import { fullFinanceAccess } from "../financeFixtures";

const dashboard = new URLSearchParams(window.location.search).has("dashboard");
const journal = new URLSearchParams(window.location.search).has("journal");
createRoot(document.getElementById("root")!).render(<AppProviders><main style={{ padding: 20 }}><h1>财务概览</h1>{journal ? <CashJournalPage fieldAccess={fullFinanceAccess("cash")} canCreate canAllocate={false} navigate={() => undefined} /> : <CashOverview canViewBalance canViewJournal={dashboard} cashAccess={fullFinanceAccess("cash")} overviewAccess={fullFinanceAccess("cash_overview")} balanceAccess={fullFinanceAccess("cash_balance")} canManage={false} navigate={() => undefined} />}</main></AppProviders>);
