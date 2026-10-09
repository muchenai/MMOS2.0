import { personName } from "../../shared/presentation/personName";
import { useCallback, useEffect } from "react";
import { Descriptions, Space, Table, Tag } from "antd";
import { CommercialDetail } from "@mmos/ui";
import { ApiError } from "../projects/api";
import type { Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { safeLink } from "../projects/fieldDefinitions";
import { settlementApi } from "./api";
import { AcceptanceActions } from "./AcceptanceActions";
import { AcceptanceV2Actions } from "./AcceptanceV2";

const statuses: Record<string, string> = { DRAFT: "草稿", SUBMITTED: "待审核", INTERNAL_APPROVED: "待客户确认", NEEDS_CHANGES: "待修改", WITHDRAWN: "已撤回", PROCESSING: "财务交接中", ACCEPTED: "已通过", VOIDED: "已作废" };
const actions: Record<string, string> = { CREATE: "创建", UPDATE: "修改", SUBMIT: "提交", APPROVE: "审核通过", REJECT: "退回", CONFIRM: "客户确认", CUSTOMER_REJECT: "客户退回", VOID: "作废", WITHDRAW: "撤回", HANDOFF: "财务交接", RETRY_BILLING: "重试财务交接" };
const invoiceLabels: Record<string, string> = { NOT_APPLICABLE: "未产生开票事项", PENDING: "待开票", UNINVOICED: "待开票", PARTIAL: "部分开票", COMPLETED: "已处理", INVOICED: "已开票", NO_INVOICE_REQUIRED: "无需开票", HIDDEN: "无权查看" };
const receiptLabels: Record<string, string> = { NOT_APPLICABLE: "暂无应收", UNPAID: "未到账", PARTIAL: "部分到账", PAID: "已到账", HIDDEN: "无权查看" };
const handoffLabels: Record<string, string> = { PENDING: "待财务处理", COMPLETED: "已处理" };
const link = (url: string) => safeLink(url) ? <a href={url} target="_blank" rel="noreferrer">查看资料</a> : "—";

export function AcceptanceDetailPage({ id, capabilities, onBack, onDenied }: { id: number; capabilities?: Capabilities; onBack: () => void; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.acceptanceDetail(id, signal), [id]));
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error); }, [state.error, onDenied]);
  const row = state.data;
  return <CommercialDetail title="验收详情" onBack={onBack}>{!row ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation="vertical" size="large" style={{ width: "100%" }}>
    <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: "project", label: "项目名称", children: row.project_name }, { key: "code", label: "项目编号", children: row.project_code }, { key: "no", label: "验收编号", children: row.acceptance_no || `第 ${row.sequence} 批` },
      { key: "title", label: "批次名称", children: row.title }, { key: "type", label: "验收类型", children: row.is_final ? "最终验收" : "阶段验收" }, { key: "status", label: "申请状态", children: <Tag>{statuses[row.status] || row.status}</Tag> },
      { key: "period", label: "验收周期", children: `${row.period_start || "—"} 至 ${row.period_end || "—"}` }, { key: "amount", label: "验收金额（CNY）", children: row.amount }, { key: "quantity", label: "数据量", children: row.quantity_description || "—" },
      { key: "scope", label: "交付范围", children: row.delivery_scope }, { key: "remarks", label: "备注", children: row.remarks || "—" },
      { key: "evidence", label: "验收截图", children: row.evidence_file_id ? <a href={`/api/v1/integrations/files/${row.evidence_file_id}/download`} target="_blank" rel="noreferrer">查看截图</a> : link(row.evidence_url) },
      { key: "file", label: "验收文件", children: row.acceptance_file_id ? <a href={`/api/v1/integrations/files/${row.acceptance_file_id}/download`} target="_blank" rel="noreferrer">下载文件</a> : link(row.acceptance_url) }, { key: "material", label: "交付资料", children: link(row.material_url) },
      ...(row.workflow_version === 1 ? [{ key: "confirm", label: "客户确认日期", children: row.confirmed_on || "—" }] : [
        { key: "handoff", label: "财务交接", children: row.billing_error_code ? "交接失败，请重试" : row.billing_request_status ? handoffLabels[row.billing_request_status] || "—" : "尚未交接" },
        { key: "invoice", label: "开票状态", children: invoiceLabels[row.invoice_status] || "—" },
        { key: "receipt", label: "到账状态", children: receiptLabels[row.receipt_status] || "—" },
      ]),
    ]} />
    {row.workflow_version === 2 ? <AcceptanceV2Actions batch={row} onChanged={state.reload} onDenied={state.deny} /> : <AcceptanceActions batch={row} onChanged={state.reload} onDenied={state.deny} />}
    {canUseObjectAction(capabilities, "annotation.view_acceptance_history", row.can_view_history) && <section><h2>操作记录</h2><Table rowKey="id" size="small" pagination={false} scroll={{ x: 500 }} dataSource={row.revisions} columns={[{ title: "动作", dataIndex: "action", render: (value: string) => actions[value] || value }, { title: "原因", dataIndex: "reason" }, { title: "操作人", dataIndex: "recorded_by_name", render: personName }, { title: "时间", dataIndex: "recorded_at", render: formatDateTime }]} /></section>}
  </Space>}</CommercialDetail>;
}
