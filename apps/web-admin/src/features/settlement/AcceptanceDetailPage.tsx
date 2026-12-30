import { ApprovalHistory } from "../todos/ApprovalProgress";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { AcceptanceHistory, AcceptanceSubmittedValues } from "./AcceptanceHistory";
import { useCallback, useEffect } from "react";
import { Descriptions, Space, Tag } from "antd";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CommercialDetail } from "@mmos/ui";
import { ApiError } from "../projects/api";
import type { Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { safeLink } from "../projects/fieldDefinitions";
import { handoffFailureMessage } from "./handoffMessage";
import { settlementApi } from "./api";
import { companyLabel } from "../projects/customerContactDefinitions";
import { AcceptanceTaxCorrection } from "./AcceptanceTax";
import { AcceptanceV2Actions } from "./AcceptanceV2";

const invoiceLabels: Record<string, string> = { NOT_APPLICABLE: "未产生开票申请", PENDING: "待开票", UNINVOICED: "待开票", PARTIAL: "部分开票", COMPLETED: "已处理", INVOICED: "已开票", NO_INVOICE_REQUIRED: "无需开票", HIDDEN: "无权查看" };
const receiptLabels: Record<string, string> = { NOT_APPLICABLE: "暂无应收", UNPAID: "未回款", PARTIAL: "部分回款", PAID: "已回款", HIDDEN: "无权查看" };
const handoffLabels: Record<string, string> = { PENDING: "待财务处理", COMPLETED: "已处理" };
const link = (url: string) => safeLink(url) ? <a href={url} target="_blank" rel="noreferrer">查看资料</a> : "—";

export function AcceptanceDetailPage({ id, capabilities, navigate, onBack, onDenied }: { id: number; capabilities?: Capabilities; navigate?: (path: string) => void; onBack: () => void; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.acceptanceDetail(id, signal), [id]));
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error); }, [state.error, onDenied]);
  const row = state.data;
  return <CommercialDetail title="验收详情" onBack={onBack}>{!row ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation="vertical" size="large" style={{ width: "100%" }}>
    {row.workflow_version===2 && row.can_view_history && <ApprovalHistory objectType="acceptance_batch" objectId={id}/>}
    <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: "project", label: "项目名称", children: row.project_name }, { key: "code", label: "项目编号", children: row.project_code }, { key: "no", label: "验收编号", children: row.acceptance_no || `第 ${row.sequence} 批` },
      { key: "company", label: "公司主体", children: companyLabel(row.company_snapshot) },
      { key: "creator", label: "创建人", children: row.recorded_by_name?.trim() && row.recorded_by_name !== "姓名未维护" ? row.recorded_by_name : "未知" },
      { key: "title", label: "批次名称", children: row.title }, { key: "type", label: "验收类型", children: row.is_final ? "最终验收" : "阶段验收" }, { key: "status", label: "申请状态", children: <EnumTag domain="acceptance" value={row.status} /> },
      { key: "period", label: "验收周期", children: !row.period_start && !row.period_end ? "—" : `${row.period_start || "—"} 至 ${row.period_end || "—"}` }, { key: "amount", label: "验收金额（元）", children: row.amount }, { key: "quantity", label: "数据量", children: row.quantity_description || "—" },
      { key: "taxBasis", label: "原单是否含税", children: row.tax_basis === "INCLUSIVE" ? "含税" : row.tax_basis === "EXCLUSIVE" ? "不含税" : "待确认" },
      { key: "taxAmount", label: "本批实际税额（元）", children: row.tax_amount ?? (row.tax_basis === "EXCLUSIVE" ? "未填写" : "待确认") },
      { key: "taxNet", label: "已确认不含税金额（元）", children: row.net_amount ?? "原单金额（税额待确认）" },
      { key: "scope", label: "交付范围", children: row.delivery_scope }, { key: "remarks", label: "备注", children: row.remarks || "—" },
      { key: "evidence", label: "验收截图", children: row.evidence_file_id ? <FilePreviewLink fileId={row.evidence_file_id} label="查看截图" /> : link(row.evidence_url) },
      { key: "file", label: "验收文件", children: row.acceptance_file_id ? <FilePreviewLink fileId={row.acceptance_file_id} label="查看文件" /> : link(row.acceptance_url) }, { key: "material", label: "交付资料", children: link(row.material_url) },
      ...(row.workflow_version === 1 ? [{ key: "confirm", label: "客户确认日期", children: row.confirmed_on || "—" }] : [
        { key: "handoff", label: "财务交接", children: row.billing_error_code ? handoffFailureMessage(row.billing_error_code) : row.billing_request_status ? handoffLabels[row.billing_request_status] || "—" : "尚未交接" },
        { key: "invoice", label: "开票状态", children: invoiceLabels[row.invoice_status] || "—" },
        { key: "receipt", label: "回款状态", children: receiptLabels[row.receipt_status] || "—" },
      ]),
    ]} />
    <AcceptanceTaxCorrection batch={row} onChanged={state.reload} onDenied={state.deny} />
    {row.workflow_version === 2 ? <AcceptanceV2Actions navigate={navigate} batch={row} onChanged={state.reload} onDenied={state.deny} /> : <Tag>历史V1验收（只读）</Tag>}
    {canUseObjectAction(capabilities, "annotation.view_acceptance_history", row.can_view_history) && <section>
      <AcceptanceSubmittedValues values={row.submitted_values} />
      <h2>操作记录</h2>
      <AcceptanceHistory revisions={row.revisions} />
    </section>}
  </Space>}</CommercialDetail>;
}
