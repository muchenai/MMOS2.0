import { useCallback, useState } from "react";
import { Space } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import type { Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { financeReturnTo } from "../../shared/navigation/financeNavigation";
import { settlementApi } from "./api";
import { InvoiceDetail } from "./InvoiceDetail";
import { ReceiptDetail } from "./ReceiptDetail";
import { FinanceEditor, ReverseButton } from "./FinanceEditor";

type Props = { id: number; capabilities?: Capabilities; navigate: (path: string) => void };
function backTarget(fallback: string): string {
  const raw = new URLSearchParams(window.location.search).get("return_to");
  const project = raw?.split("?")[0];
  return financeReturnTo(fallback, project && /^\/projects\/[1-9]\d*\/finance$/.test(project) ? [fallback, project] : [fallback]);
}
export function InvoiceRecordPage(props: Props) { return <InvoiceRecord key={props.id} {...props} />; }
function InvoiceRecord({ id, capabilities, navigate }: Props) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.invoiceDetail(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const row = state.data;
  const back = backTarget("/invoices?invoice_tab=invoices");
  return <ObjectDetailPage title={row ? `发票详情 · ${row.invoice_no}` : "发票详情"} back={{ label: back.startsWith("/projects/") ? "返回项目财务" : "返回发票列表", onClick: () => navigate(back) }} actions={row && canUseObjectAction(capabilities, "annotation.reverse_settlement_invoice", row.can_reverse) && <ReverseButton kind="invoice" allowed id={row.id} version={row.version} onChanged={state.reload} onDenied={state.deny} />}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <InvoiceDetail key={`${row.id}:${row.version}`} invoice={row} initialTab="invoice" />}
  </ObjectDetailPage>;
}
export function ReceiptRecordPage(props: Props) { return <ReceiptRecord key={props.id} {...props} />; }
function ReceiptRecord({ id, capabilities, navigate }: Props) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.receiptDetail(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const row = state.data;
  const back = backTarget("/receipts?receipt_tab=receipts");
  const canAllocate = Boolean(row && canUseObjectAction(capabilities, "annotation.allocate_settlement_receipt", row.can_allocate));
  return <ObjectDetailPage title={row ? `收款详情 · ${row.reference}` : "收款详情"} back={{ label: back.startsWith("/projects/") ? "返回项目财务" : "返回收款列表", onClick: () => navigate(back) }} actions={row && <Space>
    {canAllocate && <FinanceEditor kind="receipt" receipt={row} allowed canAllocate projectId={row.project_id} onChanged={state.reload} onDenied={state.deny} />}
    {canUseObjectAction(capabilities, "annotation.reverse_settlement_receipt", row.can_reverse) && <ReverseButton kind="receipt" allowed id={row.id} version={row.version} onChanged={state.reload} onDenied={state.deny} />}
  </Space>}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <ReceiptDetail receipt={row} capabilities={capabilities} onChanged={state.reload} onDenied={state.deny} />}
  </ObjectDetailPage>;
}
