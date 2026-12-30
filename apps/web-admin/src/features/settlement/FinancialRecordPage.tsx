import { ProjectFinancialRead } from "../../shared/finance/ProjectFinancialRead";
import { financeAllowed } from "../../shared/finance/fieldAccess";
import { useCallback, useState } from "react";
import { ObjectDetailPage } from "@mmos/ui";
import type { Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { financeReturnPathname, financeReturnTo } from "../../shared/navigation/financeNavigation";
import { settlementApi } from "./api";
import { InvoiceDetail } from "./InvoiceDetail";
import { ReceiptDetail } from "./ReceiptDetail";
import { ReverseButton } from "./ReverseButton";
import { invoiceReversalFacts } from "./reversalFacts";

type Props = { id: number; projectId?: number; capabilities?: Capabilities; navigate: (path: string) => void };
function backTarget(fallback: string): string {
  const project = financeReturnPathname();
  return financeReturnTo(
    fallback,
    project && /^\/projects\/[1-9]\d*(?:\/finance)?$/.test(project) ? [fallback, project] : [fallback],
  );
}
/** Project ledgers return to the tab (and filters) or overview page they were opened from; only this project is accepted. */
const projectBack = (projectId: number, tab: "invoices" | "receipts") =>
  financeReturnTo(`/projects/${projectId}/finance?finance_tab=${tab}`, [
    `/projects/${projectId}/finance`,
    `/projects/${projectId}`,
  ]);
function backLabel(target: string, listLabel: string): string {
  if (!target.startsWith("/projects/")) return listLabel;
  return /^\/projects\/[1-9]\d*\/finance(?:[?#]|$)/.test(target) ? "返回项目财务" : "返回项目详情";
}
export function InvoiceRecordPage(props: Props) { return <InvoiceRecord key={props.id} {...props} />; }
function InvoiceRecord({ id, projectId, capabilities, navigate }: Props) {
  const state = useResource(useCallback((signal: AbortSignal) => (projectId ? settlementApi.projectInvoiceDetail(projectId, id, signal) : settlementApi.invoiceDetail(id, signal)), [id, projectId]), { refreshOnPermissionsChanged: true });
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const row = state.data;
  const [initialTab, setInitialTab] = useState<"invoice" | "receipts">("invoice");
  const back = projectId ? projectBack(projectId, "invoices") : backTarget("/invoices?invoice_tab=invoices");
  return <ObjectDetailPage title={row ? `发票详情 · ${row.invoice_no}` : "发票详情"} back={{ label: backLabel(back, "返回发票列表"), onClick: () => navigate(back) }} actions={row && !projectId && financeAllowed(capabilities) && canUseObjectAction(capabilities, "annotation.reverse_settlement_invoice", row.can_reverse) && <ReverseButton kind="invoice" allowed id={row.id} version={row.version} facts={invoiceReversalFacts(row)} onChanged={state.reload} onDenied={state.deny} />}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <InvoiceDetail projectRead={!!projectId} key={`${row.id}:${row.version}`} invoice={row} initialTab={initialTab} canRecordReceipt={!projectId && financeAllowed(capabilities) && canUseObjectAction(capabilities, "annotation.create_settlement_receipt", row.can_record_receipt === true)} onReceiptChanged={() => { setInitialTab("receipts"); state.reload(); }} onDenied={state.deny} />}
  </ObjectDetailPage>;
}
export function ReceiptRecordPage(props: Props) { return <ReceiptRecord key={props.id} {...props} />; }
function ReceiptRecord({ id, projectId, capabilities, navigate }: Props) {
  const state = useResource(useCallback((signal: AbortSignal) => (projectId ? settlementApi.projectReceiptDetail(projectId, id, signal) : settlementApi.receiptDetail(id, signal)), [id, projectId]), { refreshOnPermissionsChanged: true });
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const row = state.data;
  const back = projectId ? projectBack(projectId, "receipts") : backTarget("/receipts?receipt_tab=receipts");
  return <ObjectDetailPage title={row ? `回款详情 · ${row.reference}` : "回款详情"} back={{ label: backLabel(back, "返回回款列表"), onClick: () => navigate(back) }}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : projectId ? <ProjectFinancialRead><ReceiptDetail receipt={row} capabilities={capabilities} onChanged={state.reload} onDenied={state.deny} /></ProjectFinancialRead> : <ReceiptDetail receipt={row} capabilities={capabilities} onChanged={state.reload} onDenied={state.deny} />}
  </ObjectDetailPage>;
}
