import { reasonTextAreaProps } from "@mmos/ui";
const Table = financeTable("invoice");
import { financeTable } from "../../shared/finance/FinanceTable";
import { canReadField } from "../../shared/finance/fieldAccess";
import { ProjectFinancialRead } from "../../shared/finance/ProjectFinancialRead";
import { ProjectRead } from "../../shared/finance/projectFinancialContext";
import { financeItems } from "../../shared/finance/financeItems";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { useCallback, useContext, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Space, Table as HistoryTable } from "antd";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { safeLink } from "../projects/fieldDefinitions";
import { GroupInvoiceEditor } from "./GroupInvoiceEditor";
import { groupApi } from "./groupApi";
import { companyLabel } from "../projects/customerContactDefinitions";
import type { Schema } from "../projects/api";
import { refreshTodos } from "../todos/api";
import { handoffFailureMessage } from "./handoffMessage";
import { InvoiceWorkFacts } from "./InvoiceWorkFacts";

type Member = Schema["AcceptanceGroupMemberOut"];
const handoffLabels: Record<string, string> = { PENDING: "等待财务交接", READY: "已交财务", FAILED: "交接失败，可补推" };

export function AcceptanceGroupDetail({ groupId, projectId, finance = false, onDenied, onChanged }: { groupId: number; projectId?: number; finance?: boolean; onDenied?: (error: Error) => void; onChanged?: () => void }) {
  const projectRead = useContext(ProjectRead) || !finance;
  const state = useResource(useCallback((signal: AbortSignal) => (projectId ? groupApi.projectFinanceGroupDetail(projectId, groupId, signal) : groupApi.detail(groupId, finance, signal)), [groupId, projectId, finance]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(error => { state.deny(error); onDenied?.(error); });
  const retryKey = useRef(createIdempotencyKey());
  const [zero, setZero] = useState(false);
  const [form] = Form.useForm<{ reason: string }>();
  const changed = () => { setZero(false); retryKey.current = createIdempotencyKey(); state.reload(); refreshTodos(); onChanged?.(); };
  const group = state.data;
  if (!group) return <ResourceState error={state.error} reload={state.reload} />;
  const content = <Space orientation="vertical" size="large" style={{ width: "100%" }}>
    <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={financeItems(group.field_access, { customer: "customer_name", amount: "amount", approved: "approved_at", handoff: "handoff_status", target: "amount", finance: "finance_status" }, [
      { key: "id", label: "合并组", children: group.id }, { key: "customer", label: "客户", children: group.customer_name },
      { key: "company", label: "公司主体", children: companyLabel(group.company_snapshot) },
      { key: "amount", label: "原审批合计（CNY）", children: group.total_amount }, { key: "approved", label: "审批时间", children: formatDateTime(group.approved_at) },
      { key: "handoff", label: "财务交接", children: handoffLabels[group.handoff_status ?? ""] },
      ...(finance ? [{ key: "target", label: "当前开票合计（CNY）", children: group.current_target_amount }, { key: "finance", label: "开票事项", children: group.finance_status === "COMPLETED" ? "已处理" : group.finance_status === "ADJUSTMENT_PENDING" ? "差额待处理" : "待处理" }] : []),
    ], projectRead)} />
    <Alert showIcon type="info" title="组内原验收、审批金额与依据已固定，不可撤销或重组。财务交接不代表已开票或到账，后续财务处理不会重开已结束的项目。" />
    {group.company_current_status === "INACTIVE" && <Alert showIcon type="warning" title="公司主体已停用，不能新开票；已有单据继续按原流程处理。" />}
    {finance && group.finance_status === "ADJUSTMENT_PENDING" && <Alert type="warning" showIcon title="已有生效发票与当前开票目标不一致，请按原有差额更正或冲销流程处理。" />}
    {group.error_code && <Alert showIcon type="warning" title={handoffFailureMessage(group.error_code, "验收审批已通过，财务交接暂未完成。补推会复用本组，保留原审批和项目状态。")} />}
    <Table<Member> aria-label="验收合并分项" rowKey="batch_id" dataSource={group.members} pagination={false} scroll={{ x: 1200 }} columns={[
      { title: "项目", render: (_, row) => `${row.project_code} · ${row.project_name}` }, { title: "验收编号", dataIndex: "acceptance_no" },
      { title: "类型", render: (_, row) => row.is_final == null ? "无权限" : row.is_final ? "最终" : "阶段" }, { title: "周期", render: (_, row) => `${row.period_start} 至 ${row.period_end}` },
      { title: "原审批金额（CNY）", dataIndex: "amount" }, ...(finance ? [{ title: "当前开票目标（CNY）", dataIndex: "current_target_amount" }] : []),
      { title: "数据量", dataIndex: "quantity_description" },
      { title: "依据", render: (_, row) => <Space wrap>{row.evidence_file_id && <FilePreviewLink fileId={row.evidence_file_id} label="查看截图" />}{row.acceptance_file_id && <FilePreviewLink fileId={row.acceptance_file_id} label="验收文件" />}{row.acceptance_url && safeLink(row.acceptance_url) && <a href={row.acceptance_url} target="_blank" rel="noreferrer">验收资料</a>}</Space> },
    ]} />
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    {finance && group.invoice_facts?.map(member => <InvoiceWorkFacts key={member.billing_request_id} member={member} />)}
    <Space wrap>{!projectId && finance && group.can_create_invoice && <GroupInvoiceEditor groupId={group.id} onChanged={changed} onDenied={error => { state.deny(error); onDenied?.(error); }} />}{!projectId && group.can_retry && <Button loading={mutation.pending} onClick={() => void mutation.run(() => groupApi.retry(group.id, retryKey.current), changed)}>补推财务交接</Button>}{!projectId && finance && group.can_complete_zero && <Button onClick={() => setZero(true)}>确认全组无需开票</Button>}</Space>
    <HistoryTable aria-label="财务交接记录" rowKey="id" size="small" pagination={false} dataSource={group.history} columns={[{ title: "交接结果", dataIndex: "status", render: (value, row) => projectRead || canReadField(row.field_access, "handoff_status") ? handoffLabels[value] ?? value : "无权限" }, { title: "失败原因", render: (_, row) => row.error_code ? handoffFailureMessage(row.error_code, "财务交接未完成") : "—" }, { title: "时间", dataIndex: "attempted_at", render: formatDateTime }]} />
    <Modal title="确认全组无需开票" open={zero} onCancel={() => setZero(false)} onOk={() => form.submit()} confirmLoading={mutation.pending} destroyOnHidden><Form form={form} layout="vertical" onFinish={values => void mutation.run(() => groupApi.completeZero(group.id, values.reason.trim()), changed)}><Form.Item name="reason" label="处理原因" rules={[{ required: true, whitespace: true, message: "请填写处理原因" }]}><Input.TextArea {...reasonTextAreaProps} /></Form.Item></Form></Modal>
  </Space>;
  return finance ? content : <ProjectFinancialRead>{content}</ProjectFinancialRead>;
}
