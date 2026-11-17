/** Isolated real components. Playwright intercepts every API request. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { Button, Space } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { InvoiceLedger } from "../../features/settlement/FinanceLedgers";
import { BillingApplicationDetail, BillingCandidates } from "../../features/settlement/BillingApplications";
import { AcceptanceTable } from "../../features/settlement/AcceptancePage";
import { AcceptanceDetailPage } from "../../features/settlement/AcceptanceDetailPage";
import TodoPage from "../../features/todos/TodoPage";
import { EMPTY_CAPABILITIES } from "../../features/projects/permissions";
import { fullFinanceAccess } from "../financeFixtures";
import { acceptance } from "../invoiceWorkflowFixture";
const access = fullFinanceAccess("invoice");
const capabilities = { ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { invoice: access } };

export function Harness() {
  const [path, setPath] = useState(() => { window.history.replaceState(null, "", "/invoices"); return "/invoices"; });
  const navigate = (target: string) => { window.history.pushState(null, "", target); setPath(target.split("?")[0]); };
  return <AppProviders><main style={{ padding: 16 }}><Space wrap style={{ marginBottom: 16 }}><Button onClick={() => navigate("/invoices")}>开票管理入口</Button><Button onClick={() => navigate("/acceptances")}>项目验收入口</Button><Button onClick={() => navigate("/acceptances/5")}>验收详情入口</Button><Button onClick={() => navigate("/billing-applications/candidates")}>PMO 开票入口</Button></Space>
    <output aria-label="当前路由">{path}</output>
    {path === "/invoices" ? <InvoiceLedger capabilities={capabilities} canManage navigate={navigate} />
      : path === "/acceptances" ? <AcceptanceTable items={[acceptance]} navigate={navigate} onChanged={() => undefined} onDenied={() => undefined} />
      : path === "/acceptances/5" ? <AcceptanceDetailPage id={5} navigate={navigate} onBack={() => navigate("/acceptances")} onDenied={() => undefined} />
      : path.startsWith("/todos/") ? <TodoPage path={path} navigate={navigate} />
      : path === "/billing-applications/candidates" ? <BillingCandidates allowed navigate={navigate} />
      : path === "/billing-applications/9" ? <BillingApplicationDetail id={9} canManage navigate={navigate} />
      : path === "/finance/billing-applications/9" ? <BillingApplicationDetail id={9} finance canManage navigate={navigate} />
      : <p>已打开历史事项详情</p>}
  </main></AppProviders>;
}
createRoot(document.getElementById("root")!).render(<Harness />);
