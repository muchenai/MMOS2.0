import { canReadField } from "../../shared/finance/fieldAccess";
import { financeItems } from "../../shared/finance/financeItems";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { useCallback } from "react";
import { Alert, Descriptions, Space } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { financeReturnPathname, financeReturnTo } from "../../shared/navigation/financeNavigation";
import { settlementApi } from "./api";
import { InvoiceWorkFacts } from "./InvoiceWorkFacts";

type Row = Schema["BillingRequestOut"];
type Props = { id: number; projectId?: number; navigate: (path: string) => void };
const invoiceLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", PENDING: "待开票", PARTIAL: "部分开票", COMPLETED: "已开票", NO_INVOICE_REQUIRED: "无需开票" };
const receiptLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", NOT_APPLICABLE: "暂无应收", UNPAID: "未回款", PARTIAL: "部分回款", PAID: "已回款" };

/** Historical billing requests are read-only details; lists live in invoice matters and project finance. */
export function BillingRequestRecordPage(props: Props) { return <BillingRequestDetail key={props.id} {...props} />; }

function BillingRequestDetail({ id, projectId, navigate }: Props) {
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    if (projectId) return { summary: undefined, count: 1, items: [await settlementApi.projectBillingRequestDetail(projectId, id, signal)] };
    return settlementApi.billingRequests({ billing_request_id: id, offset: 0, limit: 20 }, signal);
  }, [id, projectId]), { refreshOnPermissionsChanged: true });
  const detail = state.data?.items.find(row => row.id === id);
  const periodText = (row: Row) => {
    const start = projectId || canReadField(row.field_access, "period_start") ? row.period_start ?? "—" : "无权限";
    const end = projectId || canReadField(row.field_access, "period_end") ? row.period_end ?? "—" : "无权限";
    return `${start} 至 ${end}`;
  };
  const source = financeReturnPathname();
  const back = () => {
    if (projectId) { navigate(financeReturnTo(`/projects/${projectId}/finance?finance_tab=requests`, [`/projects/${projectId}/finance`])); return; }
    const allowed = ["/invoices", "/todos", ...(source && /^\/projects\/[1-9]\d*\/finance$/.test(source) ? [source] : [])];
    navigate(financeReturnTo("/invoices?invoice_tab=matters", allowed));
  };
  return <section aria-label="开票申请详情"><ObjectDetailPage title="开票申请详情" back={{ label: projectId ? "返回项目财务" : source === "/todos" ? "返回待开票" : "返回开票申请", onClick: back }}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : !detail ? <Alert showIcon type="warning" title="未找到该开票申请，或当前账号无权查看。" /> : <Space orientation="vertical" size="large" style={{ width: "100%" }}><Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={financeItems(detail.field_access, { project: "project_name", code: "project_code", customer: "customer_name", pm: "pm_name", no: "acceptance_no", amount: "amount", target: "amount", type: "is_final", time: "approved_at", invoice: "status", receipt: "receipt_status", file: "evidence_file" }, [
      { key: "project", label: "项目名称", children: detail.project_name }, { key: "code", label: "项目编号", children: detail.project_code }, { key: "customer", label: "开票对接方", children: detail.customer_name },
      { key: "pm", label: "项目经理", children: detail.pm_name }, { key: "no", label: "验收编号", children: detail.acceptance_no }, { key: "amount", label: "原交接金额（元）", children: detail.amount }, { key: "target", label: "当前开票目标（元）", children: detail.current_target_amount ?? detail.amount },
      { key: "type", label: "验收类型", children: detail.is_final ? "最终验收" : "阶段验收" }, { key: "period", label: "验收周期", children: periodText(detail) }, { key: "time", label: "审核通过时间", children: formatDateTime(detail.approved_at) },
      { key: "invoice", label: "开票状态", children: invoiceLabels[detail.invoice_status ?? ""] || "—" }, { key: "receipt", label: "回款状态", children: receiptLabels[detail.receipt_status ?? ""] || "—" }, { key: "file", label: "交付依据截图", children: detail.evidence_file_id ? <FilePreviewLink fileId={detail.evidence_file_id} label="查看截图" /> : "—" },
      { key: "created", label: "事项生成时间", children: formatDateTime(detail.created_at) }, { key: "completed", label: "处理完成时间", children: formatDateTime(detail.completed_at) },
    ], !!projectId)} />{detail.invoice_facts && <InvoiceWorkFacts member={detail.invoice_facts} />}<Alert type="info" showIcon title="历史记录（只读）" /></Space>}
  </ObjectDetailPage></section>;
}
