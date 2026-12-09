import { ProjectFinancialRead } from "../../shared/finance/ProjectFinancialRead";
import { financeAllowed } from "../../shared/finance/fieldAccess";
import { useCallback, useContext, useEffect, useState } from "react";
import { Alert, Button, Descriptions, Table, Tabs } from "antd";
import { ApiError, type Capabilities, type Project } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi } from "./api";
import { InvoiceLedger, ReceiptList, ReceivableList } from "./FinanceLedgers";
import { updateFinanceQuery } from "../../shared/navigation/financeNavigation";
import { PilotNavigationContext } from "../../shared/navigation/pilotNavigation";
import { usePersistedEntityState } from "../../shared/navigation/usePersistedState";
import { InvoiceMatters } from "./InvoiceMatters";
import { QuotationAdjustmentPanel } from "../quotations/QuotationAdjustmentPanel";

type FinancePermissions = Pick<Project, "can_view_settlement_summary" | "can_view_settlement_invoice" | "can_view_settlement_receipt" | "can_view_settlement_receivable">;
const labels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", NOT_APPLICABLE: "暂无", PENDING: "待开票", COMPLETED: "开票申请已完成", NO_INVOICE_REQUIRED: "无需开票", UNINVOICED: "未开票", PARTIAL: "部分完成", INVOICED: "已开票", UNPAID: "未回款", PAID: "已收齐", HIDDEN: "无权限" };
function FinanceSummary({ projectId, capabilities, onDenied, onAdjustments }: { projectId: number; capabilities?: Capabilities; onDenied: (error: Error) => void; onAdjustments?: () => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.summary(projectId, signal), [projectId]));
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const data = state.data;
  return <>
    {data.quotation_adjustment_pending && <Alert type="warning" showIcon title="报价调整有未处理财务差额，请核对并处理相关票款。" action={onAdjustments && <Button onClick={onAdjustments}>查看财务差额</Button>} />}
    <Descriptions bordered column={3} items={[
      { key: "invoice", label: "开票状态", children: labels[data.invoice_status] ?? data.invoice_status },
      { key: "receipt", label: "回款状态", children: labels[data.receipt_status] ?? data.receipt_status },
      ...([["accepted_amount", "客户确认金额"], ["invoiced_amount", "开票金额"], ["received_amount", "已核销金额"], ["outstanding_amount", "待收金额"], ["overdue_amount", "逾期金额"], ["unallocated_amount", "未分配预收款"]] as const).map(([key, label]) => ({ key, label: `${label}（元）`, children: data[key] ?? "—" })),
    ]} />
    <Table rowKey="acceptance_id" size="small" pagination={false} dataSource={data.batches} scroll={{ x: 900 }} columns={[
        { title: "批次", render: (_, row) => `第 ${row.sequence} 批 · ${row.title}` },
        { title: "开票状态", dataIndex: "invoice_status", render: (value: string) => labels[value] ?? value },
        { title: "回款状态", dataIndex: "receipt_status", render: (value: string) => labels[value] ?? value },
        { title: "已开票（元）", dataIndex: "invoiced_amount" }, { title: "已核销（元）", dataIndex: "received_amount" },
        { title: "待收（元）", dataIndex: "outstanding_amount" }, { title: "逾期（元）", dataIndex: "overdue_amount" },
      ]} />
  </>;
}

type ProjectFinanceProps = { projectId: number; projectType?: Project["project_type"]; permissions: FinancePermissions; capabilities?: Capabilities; canViewQuotation?: boolean; canManage?: boolean; canRecord?: boolean; canAllocate?: boolean; initialTab?: string; onTabChange?: (key: string) => void; onDenied?: (error: Error) => void; onChanged?: () => void; navigate?: (path: string) => void };

export function ProjectFinance(props: ProjectFinanceProps) {
  return <ProjectFinanceView key={props.projectId} {...props} />;
}

function ProjectFinanceView({ projectId, projectType, permissions, capabilities, canViewQuotation = false, canManage = false, canRecord = false, canAllocate = false, initialTab, onTabChange, onDenied, onChanged, navigate }: ProjectFinanceProps) {
  const navStore = useContext(PilotNavigationContext)?.store ?? null;
  const [persistedTab, setPersistedTab] = usePersistedEntityState<string>("detail.projectFinance.tab", projectId, "batches", {
    normalize: (raw, fallback) => (typeof raw === "string" && raw ? raw : fallback),
  });
  const [activeTab, setActiveTab] = useState<string>(() => new URLSearchParams(window.location.search).get("finance_tab") || initialTab || persistedTab);
  useEffect(() => {
    if (navStore && activeTab) {
      navStore.writeLru("detail.projectFinance.tab", String(projectId), activeTab);
    }
    const current = new URLSearchParams(window.location.search).get("finance_tab");
    if (!current && activeTab && activeTab !== "batches") {
      updateFinanceQuery({ finance_tab: activeTab });
    }
  }, [navStore, projectId, activeTab]);
  useEffect(() => {
    const onPopState = () => {
      const next = new URLSearchParams(window.location.search).get("finance_tab");
      if (next) {
        setActiveTab(next);
        setPersistedTab(next);
      } else {
        setActiveTab(initialTab ?? "batches");
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [initialTab, setPersistedTab]);
  const changeTab = (key: string) => { setActiveTab(key); setPersistedTab(key); updateFinanceQuery({ finance_tab: key }); onTabChange?.(key); };
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState<Error>();
  const deny = useCallback((denied: Error) => { setError(denied); onDenied?.(denied); }, [onDenied]);
  const canViewAdjustments = (projectType === "ORDINARY" || projectType === "SUBPROJECT") && canViewQuotation && (permissions.can_view_settlement_invoice || permissions.can_view_settlement_receipt);
  const keys = [
    ...(permissions.can_view_settlement_summary ? ["batches"] : []),
    ...(permissions.can_view_settlement_invoice ? ["invoices", "requests"] : []),
    ...(permissions.can_view_settlement_receivable ? ["receivables"] : []),
    ...(permissions.can_view_settlement_receipt ? ["receipts"] : []),
    ...(canViewAdjustments ? ["adjustments"] : []),
  ];
  const selected = keys.includes(activeTab) ? activeTab : keys[0];
  const refresh = () => { setError(undefined); setRevision((value) => value + 1); };
  const changed = () => { refresh(); onChanged?.(); };
  if (error) return <ResourceState error={error} reload={refresh} />;
  const financial = financeAllowed(capabilities);
  const scope = { projectId, capabilities, onDenied: deny, onChanged: refresh, navigate };
  const tabs = [
    { key: "batches", label: "分批进度", children: <FinanceSummary projectId={projectId} capabilities={capabilities} onDenied={deny} onAdjustments={canViewAdjustments ? () => changeTab("adjustments") : undefined} /> },
    { key: "adjustments", label: "报价财务差额", children: <QuotationAdjustmentPanel projectId={projectId} onDenied={deny} onChanged={changed} /> },
    { key: "requests", label: "开票申请", children: <InvoiceMatters navigate={navigate} projectId={projectId} access={capabilities?.finance_fields?.invoice} onDenied={deny} /> },
    { key: "invoices", label: "发票", children: <InvoiceLedger {...scope} onChanged={changed} embedded canManage={financial && canManage} /> },
    { key: "receivables", label: "应收明细", children: <ReceivableList {...scope} /> },
    { key: "receipts", label: "回款", children: <ReceiptList {...scope} canRecord={financial && canRecord} canAllocate={financial && canAllocate} /> },
  ];
  return <ProjectFinancialRead>
    <Button onClick={refresh}>{selected === "batches" ? "刷新财务汇总" : "刷新财务"}</Button>
    <Tabs activeKey={selected} onChange={changeTab} destroyOnHidden items={tabs.filter((tab) => keys.includes(tab.key)).map((tab) => ({ ...tab, children: tab.key === selected ? <div key={`${tab.key}-${revision}`}>{tab.children}</div> : null }))} />
  </ProjectFinancialRead>;
}
