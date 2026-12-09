import { CheckCircleOutlined, FileTextOutlined, WalletOutlined } from "@ant-design/icons";
import { Progress, Spin, Tabs, Tag, Tooltip, type TabsProps } from "antd";
import { lazy, Suspense, useCallback, useEffect, type ReactNode } from "react";
import { usePersistedEntityState } from "../../shared/navigation/usePersistedState";
import { settlementApi } from "../settlement/api";
import { ApiError, type Capabilities, type Project, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";
import { formatCashDisplay } from "../operations/cashDisplay";
import "./project-acceptance-finance.css";

const ProjectAcceptances = lazy(() => import("../settlement/ProjectAcceptances").then(m => ({ default: m.ProjectAcceptances })));
const InvoiceLedger = lazy(() => import("../settlement/FinanceLedgers").then(m => ({ default: m.InvoiceLedger })));
const ReceiptList = lazy(() => import("../settlement/FinanceLedgers").then(m => ({ default: m.ReceiptList })));
const recordFallback = <div style={{ padding: 24, textAlign: "center" }}><Spin /></div>;

const invoiceLabels: Record<string, string> = {
  NOT_APPLICABLE: "暂无开票申请", UNINVOICED: "未开票", PENDING: "有待开票申请", COMPLETED: "开票申请已完成",
  PARTIAL: "部分开票", INVOICED: "已开票", NO_INVOICE_REQUIRED: "无需开票", ADJUSTMENT_PENDING: "差额待处理", HIDDEN: "无权查看",
};
const receiptLabels: Record<string, string> = {
  NOT_APPLICABLE: "暂无回款", UNPAID: "未回款", PARTIAL: "部分回款", PAID: "已收齐", ADJUSTMENT_PENDING: "差额待处理", HIDDEN: "无权查看",
};
function statusTag(value: string, labels: Record<string, string>) {
  const color = ["COMPLETED", "INVOICED", "PAID", "NO_INVOICE_REQUIRED"].includes(value) ? "success"
    : ["PARTIAL", "PENDING", "ADJUSTMENT_PENDING"].includes(value) ? "processing" : "default";
  return <Tag color={color}>{labels[value] ?? "待核对"}</Tag>;
}
const money = (value: string | null | undefined) => value == null ? "—" : formatCashDisplay(value);
function Ratio({ value, total, label }: { value?: string | null; total?: string | null; label: string }) {
  if (value == null || total == null || !Number.isFinite(Number(value)) || !Number.isFinite(Number(total)) || Number(total) <= 0) return null;
  const percent = Number(value) / Number(total) * 100;
  return <Tooltip title={`${label}，${money(value)} / ${money(total)} 元`} mouseEnterDelay={0.5}>
    <Progress aria-label={label} percent={Math.min(100, Math.max(0, percent))} format={() => `${Number(percent.toFixed(1))}%`} size="small" />
  </Tooltip>;
}
function StatusCard({ title, icon, children }: { title: string; icon: ReactNode; children: ReactNode }) {
  return <section className="project-commercial-status" aria-label={title}>
    <h3>{icon}{title}</h3>{children}
  </section>;
}
function StatusCards({ project, summary }: { project: Project; summary?: Schema["ProjectSettlementSummary"] }) {
  const invoiceStatus = summary?.invoice_status ?? project.invoice_status;
  const receiptStatus = summary?.receipt_status ?? project.receipt_status;
  const acceptance = summary?.acceptance_summary || project.acceptance_summary || "尚无验收批次";
  return <div className="project-commercial-statuses">
    <StatusCard title="验收情况" icon={<CheckCircleOutlined aria-hidden />}>
      <div className="project-commercial-state">{acceptance}</div>
      {summary?.accepted_amount != null && <div className="project-commercial-amount"><span>已确认金额</span><strong>{money(summary.accepted_amount)}<small>元</small></strong></div>}
    </StatusCard>
    {project.can_view_finance && <>
      <StatusCard title="开票状态" icon={<FileTextOutlined aria-hidden />}>
        <div className="project-commercial-state">{statusTag(invoiceStatus, invoiceLabels)}</div>
        {summary && invoiceStatus !== "HIDDEN" && <>
          <div className="project-commercial-amount"><span>累计开票</span><strong>{money(summary.invoiced_amount)}<small>元</small></strong></div>
          <Ratio value={summary.invoiced_amount} total={summary.accepted_amount} label="已确认金额开票进度" />
        </>}
      </StatusCard>
      <StatusCard title="回款状态" icon={<WalletOutlined aria-hidden />}>
        <div className="project-commercial-state">{statusTag(receiptStatus, receiptLabels)}</div>
        {summary && receiptStatus !== "HIDDEN" && <>
          <div className="project-commercial-amount"><span>已核销回款</span><strong>{money(summary.received_amount)}<small>元</small></strong></div>
          <Ratio value={summary.received_amount} total={summary.invoiced_amount} label="已开票金额回款进度" />
          {summary.outstanding_amount != null && <div className="project-commercial-pending">待收 {money(summary.outstanding_amount)} 元{Number(summary.overdue_amount) > 0 && <span> · 逾期 {money(summary.overdue_amount)} 元</span>}</div>}
        </>}
      </StatusCard>
    </>}
  </div>;
}

function AuthorizedStatusCards({ project, onDenied }: { project: Project; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    const summary = await settlementApi.summary(project.project_id, signal);
    if (summary.project_id !== project.project_id) throw new Error("项目财务汇总不匹配，请重试。");
    return summary;
  }, [project.project_id]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <StatusCards project={project} summary={state.data} />;
}

type ProjectAcceptanceFinanceProps = {
  project: Project; capabilities?: Capabilities; canViewAcceptance: boolean; canCreateAcceptance: boolean;
  navigate: (path: string) => void; onChanged: () => void; onDenied: (error: Error) => void;
};

export function ProjectAcceptanceFinance(props: ProjectAcceptanceFinanceProps) {
  return <ProjectAcceptanceFinanceView key={props.project.project_id} {...props} />;
}

function ProjectAcceptanceFinanceView({ project, capabilities, canViewAcceptance, canCreateAcceptance, navigate, onChanged, onDenied }: ProjectAcceptanceFinanceProps) {
  const returnBasePath = `/projects/${project.project_id}`;
  const records: NonNullable<TabsProps["items"]> = [];
  if (canViewAcceptance || canCreateAcceptance || project.member_actions?.includes("acceptance_read")) {
    records.push({
      key: "acceptances", label: "验收记录",
      children: <Suspense fallback={recordFallback}><ProjectAcceptances projectId={project.project_id} projectSource={project} capabilities={capabilities} canView={canViewAcceptance} canCreate={canCreateAcceptance} navigate={navigate} onChanged={onChanged} onDenied={onDenied} /></Suspense>,
    });
  }
  if (project.can_view_settlement_invoice) {
    records.push({
      key: "invoices", label: "开票记录",
      children: <Suspense fallback={recordFallback}><InvoiceLedger embedded canManage={false} projectId={project.project_id} returnBasePath={returnBasePath} capabilities={capabilities} navigate={navigate} onChanged={onChanged} onDenied={onDenied} /></Suspense>,
    });
  }
  if (project.can_view_settlement_receipt) {
    records.push({
      key: "receipts", label: "回款记录",
      children: <Suspense fallback={recordFallback}><ReceiptList canRecord={false} projectId={project.project_id} returnBasePath={returnBasePath} capabilities={capabilities} navigate={navigate} onDenied={onDenied} /></Suspense>,
    });
  }
  const defaultTab = records[0]?.key ?? "acceptances";
  const [savedTab, setSavedTab] = usePersistedEntityState<string>(
    "detail.projectAcceptanceFinance.tab",
    project.project_id,
    defaultTab,
    { normalize: (raw, fallback) => (typeof raw === "string" && raw ? raw : fallback) },
  );
  const activeTab = records.some(item => item.key === savedTab) ? savedTab : defaultTab;
  return <div className="project-acceptance-finance">
    {project.can_view_settlement_summary
      ? <AuthorizedStatusCards key={`${project.project_id}:${project.version}`} project={project} onDenied={onDenied} />
      : <StatusCards project={project} />}
    {records.length > 0 && <Tabs key={project.project_id} className="project-commercial-records" aria-label="验收与回款明细" type="card" tabBarGutter={0} activeKey={activeTab} onChange={setSavedTab} items={records} />}
  </div>;
}
