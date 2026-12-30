import type { Capabilities } from "./api";
import { CustomerVisitLedger } from "./CustomerVisits";

export function customerVisitTabs(capabilities: Capabilities | undefined, customerId: number, companyId?: number) {
  const operations = capabilities?.operations;
  if (!operations?.["annotation.view_customer_visits"]) return [];
  const canManage = operations["annotation.manage_customer_visits"] === true;
  return [{
    key: "visits", label: "客户拜访", destroyOnHidden: true,
    children: <CustomerVisitLedger
      key={`${customerId}-${companyId}-${canManage}-${operations["annotation.view_customer_contacts"]}`}
      customerId={customerId} companyId={companyId} canManage={canManage}
    />,
  }];
}
