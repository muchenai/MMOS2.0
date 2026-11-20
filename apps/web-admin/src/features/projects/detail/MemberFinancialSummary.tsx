import { useCallback } from "react";
import { Descriptions } from "antd";
import { api } from "../api";
import { useResource } from "../useResource";
import { ResourceState } from "../ResourceState";
import { formatCashDisplay } from "../../operations/cashDisplay";

const statuses: Record<string, string> = {
  NOT_APPLICABLE: "暂无", UNINVOICED: "未开票", PENDING: "待处理", COMPLETED: "已处理",
  PARTIAL: "部分完成", INVOICED: "已开完", UNPAID: "未回款", PAID: "已收齐",
};

export function MemberFinancialSummary({ projectId, actions }: { projectId: number; actions: string[] }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.projectMemberFinancialSummary(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  const data = state.data;
  if (!data) return <ResourceState error={state.error} reload={state.reload} />;
  const items = [
    { key: "invoiceStatus", label: "开票状态", children: statuses[data.invoice_status] ?? "—" },
    { key: "receiptStatus", label: "回款状态", children: statuses[data.receipt_status] ?? "—" },
  ];
  if (actions.includes("quote")) {
    items.push({ key: "method", label: "计价方式", children: data.quote_pricing_method ?? "—" },
      { key: "quote", label: "报价单价", children: data.quote_unit_price ?? "—" });
  }
  if (actions.includes("invoice")) items.push({ key: "invoice", label: "累计开票", children: data.invoiced_amount == null ? "—" : formatCashDisplay(data.invoiced_amount) });
  if (actions.includes("receipt")) items.push({ key: "receipt", label: "累计回款", children: data.received_amount == null ? "—" : formatCashDisplay(data.received_amount) });
  return <Descriptions aria-label="项目财务" size="small" column={{ xs: 1, md: 2 }} items={items} />;
}
