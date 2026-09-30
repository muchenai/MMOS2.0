import { useCallback } from "react";
import { Alert, Button, Descriptions, Divider, Space, Table } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi } from "./api";
import { AcceptanceTable } from "./AcceptancePage";
import { AcceptanceEditor } from "./AcceptanceActions";
const labels: Record<string, string> = { NOT_APPLICABLE: "暂无", UNINVOICED: "未开票", PARTIAL: "部分完成", INVOICED: "已开票", UNPAID: "未收款", PAID: "已收齐", HIDDEN: "无权限" };
export function ProjectSettlement({ projectId, navigate, onChanged, onDenied }: { projectId: number; navigate: (path: string) => void; onChanged: () => void; onDenied?: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.summary(projectId, signal), [projectId]));
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const deny = (error: Error) => { state.deny(error); onDenied?.(error); };
  const data = state.data;
  const refresh = () => { state.reload(); onChanged(); };
  const pending = data.batches.filter((row) => row.status === "SUBMITTED" || row.status === "INTERNAL_APPROVED").map((row) => row.sequence);
  return <><Divider titlePlacement="left">分批验收与结算</Divider><Space wrap><Button onClick={state.reload}>刷新验收与结算</Button>{data.can_create_acceptance && <AcceptanceEditor projectId={projectId} onChanged={refresh} onDenied={deny} />}</Space>
    <Alert type="info" title={`验收：${data.acceptance_summary}；当前待处理批次：${pending.length ? pending.join("、") : "无"}`} />
    {data.can_view_finance && <Descriptions bordered column={3} items={[
      { key: "invoice", label: "开票状态", children: labels[data.invoice_status] ?? data.invoice_status }, { key: "receipt", label: "收款状态", children: labels[data.receipt_status] ?? data.receipt_status },
      ...([ ["accepted_amount", "客户确认金额"], ["invoiced_amount", "开票金额"], ["received_amount", "核销收款金额"], ["outstanding_amount", "待收金额"], ["overdue_amount", "逾期金额"], ["unallocated_amount", "未分配预收款"] ] as const).map(([key, label]) => ({ key, label: `${label}（CNY）`, children: data[key] ?? "—" })),
    ]} />}
    {data.can_view_finance && <Table rowKey="acceptance_id" size="small" pagination={false} dataSource={data.batches} columns={[
      { title: "批次", render: (_, row) => `第 ${row.sequence} 批 · ${row.title}` },
      { title: "开票状态", dataIndex: "invoice_status", render: (value: string) => labels[value] ?? value }, { title: "收款状态", dataIndex: "receipt_status", render: (value: string) => labels[value] ?? value },
      { title: "已开票（CNY）", dataIndex: "invoiced_amount" }, { title: "已核销（CNY）", dataIndex: "received_amount" }, { title: "待收（CNY）", dataIndex: "outstanding_amount" }, { title: "逾期（CNY）", dataIndex: "overdue_amount" },
    ]} />}
    <AcceptanceTable items={data.batches} navigate={navigate} onChanged={refresh} onDenied={deny} />
  </>;
}
