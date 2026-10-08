import { useCallback, useEffect, useState } from "react";
import { Button, Descriptions, Table, Tabs } from "antd";
import { ApiError } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi } from "./api";
import { InvoiceLedger, ReceiptList, ReceivableList } from "./FinanceLedgers";
import { BillingRequests } from "./BillingRequests";

const labels: Record<string, string> = { NOT_APPLICABLE: "暂无", UNINVOICED: "未开票", PARTIAL: "部分完成", INVOICED: "已开票", UNPAID: "未收款", PAID: "已收齐", HIDDEN: "无权限" };
export function ProjectFinance({ projectId, canManage = false, canRecord = false, onDenied }: { projectId: number; canManage?: boolean; canRecord?: boolean; onDenied?: (error: Error) => void }) {
  const [activeTab, setActiveTab] = useState("batches");
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.summary(projectId, signal), [projectId]));
  const denyResource = state.deny;
  const deny = useCallback((error: Error) => { denyResource(error); onDenied?.(error); }, [denyResource, onDenied]);
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied?.(state.error);
    if (state.data && !state.data.can_view_finance) deny(new ApiError(403, "无权查看项目财务"));
  }, [state.error, state.data, onDenied, deny]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (!state.data.can_view_finance) return null;
  const data = state.data;
  const scope = { projectId, onDenied: deny, onChanged: state.reload };
  return <>
    <Button onClick={state.reload}>刷新财务汇总</Button>
    <Descriptions bordered column={3} items={[
      { key: "invoice", label: "开票状态", children: labels[data.invoice_status] ?? data.invoice_status },
      { key: "receipt", label: "收款状态", children: labels[data.receipt_status] ?? data.receipt_status },
      ...([["accepted_amount", "客户确认金额"], ["invoiced_amount", "开票金额"], ["received_amount", "核销收款金额"], ["outstanding_amount", "待收金额"], ["overdue_amount", "逾期金额"], ["unallocated_amount", "未分配预收款"]] as const).map(([key, label]) => ({ key, label: `${label}（CNY）`, children: data[key] ?? "—" })),
    ]} />
    <Tabs activeKey={activeTab} onChange={setActiveTab} destroyOnHidden items={[
      { key: "batches", label: "分批进度", children: <Table rowKey="acceptance_id" size="small" pagination={false} dataSource={data.batches} scroll={{ x: 900 }} columns={[
        { title: "批次", render: (_, row) => `第 ${row.sequence} 批 · ${row.title}` },
        { title: "开票状态", dataIndex: "invoice_status", render: (value: string) => labels[value] ?? value },
        { title: "收款状态", dataIndex: "receipt_status", render: (value: string) => labels[value] ?? value },
        { title: "已开票（CNY）", dataIndex: "invoiced_amount" }, { title: "已核销（CNY）", dataIndex: "received_amount" },
        { title: "待收（CNY）", dataIndex: "outstanding_amount" }, { title: "逾期（CNY）", dataIndex: "overdue_amount" },
      ]} /> },
      { key: "requests", label: "待开票事项", children: <BillingRequests projectId={projectId} onDenied={deny} /> },
      { key: "invoices", label: "开票台账", children: <InvoiceLedger {...scope} embedded canManage={canManage} /> },
      { key: "receivables", label: "应收明细", children: <ReceivableList {...scope} /> },
      { key: "receipts", label: "收款台账", children: <ReceiptList {...scope} canRecord={canRecord} /> },
    ]} />
  </>;
}
