import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ObjectDetailPage } from "@mmos/ui";
import { Alert, Button, Collapse, Descriptions, Space, Table, Typography } from "antd";
import type { Capabilities } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { financeReturnTo } from "../../shared/navigation/financeNavigation";
import { canReadFinanceApprovals } from "./access";
import { financeApprovalApi, type FinanceApprovalDetail } from "./api";
import { conclusionLabels, financeApprovalBase, financeApprovalSectionPath, financeApprovalSections, hasProjectFields, paymentStatusLabel, projectMatchLabels, readStatusLabels, sourceDiagnostic } from "./presentation";
import { SourceApplication } from "./SourceApplication";

function RetryRead({ record, onQueued, deny }: { record: FinanceApprovalDetail; onQueued: () => void; deny: (error: Error) => void }) {
  const key = useRef(createIdempotencyKey());
  const active = useRef(true);
  useLayoutEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const mutation = useMutation(deny);
  return <Space orientation="vertical">
    <Button aria-label="重新读取" loading={mutation.pending} onClick={() => { if (active.current) void mutation.run(() => financeApprovalApi.retry(record.id, record.version, key.current), onQueued); }}>重新读取</Button>
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
  </Space>;
}
function AttachmentDownload({ recordId, index, deny }: { recordId: number; index: number; deny: (error: Error) => void }) {
  const mutation = useMutation(deny);
  return <Space orientation="vertical">
    <Button loading={mutation.pending} onClick={() => { void mutation.run(() => financeApprovalApi.download(recordId, index), blob => {
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `approval-${recordId}-attachment-${index + 1}.bin`;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }); }}>下载附件</Button>
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
  </Space>;
}
const jobStateLabels: Record<string, string> = { PENDING: "等待处理", PROCESSING: "读取中", SUCCEEDED: "读取成功", FAILED: "读取失败", STALE: "已被较新读取替代" };

export function FinanceApprovalRecordPage({ path, recordId, capabilities, navigate }: { path: string; recordId: number; capabilities: Capabilities; navigate: (path: string, options?: { replace?: boolean }) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => financeApprovalApi.detail(recordId, signal), [recordId]), { refreshOnPermissionsChanged: true });
  const [queued, setQueued] = useState(false);
  const row = state.data;
  const loan = row?.approval_type === "LOAN_REQUEST";
  useEffect(() => {
    if (!row || !financeApprovalSections.some(section => section.type === row.approval_type)) return;
    const canonical = `${financeApprovalSectionPath(row.approval_type)}/records/${recordId}`;
    if (path !== canonical) navigate(canonical + window.location.search + window.location.hash, { replace: true });
  }, [row, path, recordId, navigate]);
  return <ObjectDetailPage title="财务审批详情" back={{ label: "返回审批列表", onClick: () => navigate(financeReturnTo(row ? financeApprovalSectionPath(row.approval_type) : financeApprovalBase, [financeApprovalBase, ...financeApprovalSections.map(section => financeApprovalSectionPath(section.type))])) }}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation="vertical" size="large" style={{ width: "100%" }}>
      {row.read_status === "FAILED" && <Alert showIcon type="warning" title={row.last_success_at ? "本次读取失败，保留上次成功内容。" : "本次读取失败，尚无成功读取内容。"} description={sourceDiagnostic(row.failure_reason)} />}
      {row.read_status === "PENDING" && <Alert showIcon type="info" title={row.last_success_at ? "本次读取尚未完成；已有成功内容继续保留。" : "本次读取尚未完成，尚无成功读取内容。"} />}
      {queued && <Alert showIcon type="info" title="读取任务已提交，请刷新查看处理结果。" />}
      <Descriptions bordered column={{ xs: 1, md: 2 }} items={[
        { key: "id", label: "记录编号", children: row.id }, { key: "type", label: "审批类型", children: financeApprovalSections.find(section => section.type === row.approval_type)?.label || row.approval_type },
        { key: "instance", label: "飞书审批单号", children: row.serial_number || (typeof row.application.serial_number === "string" ? row.application.serial_number : "—") },
        { key: "requested", label: loan ? "申请借款金额" : "申请金额", children: (row.requested_amount ?? row.application.requested_amount) == null ? "—" : `${row.requested_amount ?? row.application.requested_amount} ${row.currency}` },
        { key: "conclusion", label: "审批结论", children: conclusionLabels[row.conclusion] || row.conclusion || "未提供" }, { key: "amount", label: "审批通过金额", children: row.approved_amount == null ? "未提供" : `${row.approved_amount} ${row.currency}` },
        { key: "project", label: "项目名称", children: row.project_name || "未匹配" }, { key: "code", label: "项目编号", children: row.project_code || "未提供" },
        { key: "match", label: "项目匹配结果", children: projectMatchLabels[row.project_match] || row.project_match || "待核对" }, { key: "reason", label: "匹配说明", children: row.match_reason || "—" },
        { key: "read", label: "读取状态", children: readStatusLabels[row.read_status] || "待读取" }, { key: "attempt", label: "本次尝试时间", children: formatDateTime(row.last_attempt_at) },
        { key: "success", label: "最后成功读取时间", children: formatDateTime(row.last_success_at) }, { key: "updated", label: "记录更新时间", children: formatDateTime(row.updated_at) },
        { key: "invoice", label: "报销发票号码", children: row.invoice_number || "未提供" }, { key: "invoiceConfirmed", label: "发票确认", children: row.invoice_confirmed ? "已确认" : "未确认" },
        { key: "paid", label: loan ? "已放款金额" : "已付金额", children: row.paid_amount == null ? "尚无可核对付款结果" : `${row.paid_amount} ${row.currency}` },
        { key: "unpaid", label: loan ? "待放款金额" : "未付金额", children: row.unpaid_amount == null ? "尚无可核对付款结果" : `${row.unpaid_amount} ${row.currency}` },
        { key: "payment", label: loan ? "放款状态" : "付款状态", children: paymentStatusLabel(row.payment_status, loan) },
        { key: "difference", label: loan ? "放款差额（实放－审批）" : "付款差额（实付－审批）", children: row.payment_difference == null ? "尚无可核对付款结果" : `${row.payment_difference} ${row.currency}` },
        { key: "cost", label: "项目成本", children: "尚未接入" },
      ].filter(item => (hasProjectFields(row.approval_type) || !["project", "code", "match", "reason", "cost"].includes(item.key)) && (row.approval_type === "EXPENSE_CLAIM" || !["invoice", "invoiceConfirmed"].includes(item.key)))} />
      <Space wrap><Button onClick={() => { setQueued(false); state.reload(); }}>刷新</Button>{row.can_retry && canReadFinanceApprovals(capabilities) && <RetryRead key={`${row.id}:${row.version}`} record={row} onQueued={() => { setQueued(true); state.reload(); }} deny={state.deny} />}</Space>
      <section aria-label="原申请内容"><Typography.Title level={4}>原申请内容</Typography.Title><SourceApplication application={Object.fromEntries(Object.entries(row.application).filter(([key]) => !["serial_number", "requested_amount"].includes(key)))} /></section>
      <section aria-label="来源附件"><Typography.Title level={4}>来源附件</Typography.Title>
        <Typography.Paragraph type="secondary">来源引用用于追溯。尚未取得受控访问能力的附件保留原引用及原因。</Typography.Paragraph>
        <Table rowKey="key" dataSource={row.attachments.map((attachment, index) => ({ ...attachment, index, key: `${attachment.source_field_id}:${index}` }))} pagination={false} scroll={{ x: 800 }} locale={{ emptyText: "暂无来源附件引用" }} columns={[
          { title: "附件名称", dataIndex: "name", render: value => value || "未提供" }, { title: "来源引用", dataIndex: "source_reference", render: value => <span style={{ overflowWrap: "anywhere" }}>{value || "未提供"}</span> },
          { title: "来源字段", dataIndex: "source_field_id", render: value => value || "未提供" }, { title: "访问状态", dataIndex: "status", render: value => value === "CONTROLLED" ? "受控下载" : "暂不可访问" }, { title: "原因", dataIndex: "reason", render: value => value || "尚无受控下载地址" },
          { title: "操作", render: (_, attachment) => attachment.status === "CONTROLLED" && attachment.download_path ? <Space wrap>
            <AttachmentDownload key={`${row.id}:${row.version}:${attachment.index}`} recordId={row.id} index={attachment.index} deny={state.deny} />
          </Space> : "—" },
        ]} />
      </section>
      <Collapse items={[{ key: "sync", label: "同步记录与来源信息", children: <section aria-label="读取任务记录">
        <Descriptions items={[{ key: "source", label: "来源实例标识", children: row.source_instance_code }, { key: "definition", label: "来源流程编号", children: row.source_approval_code }]} />
        <Table rowKey="id" dataSource={row.jobs} pagination={false} scroll={{ x: 900 }} locale={{ emptyText: "暂无读取任务记录" }} columns={[
          { title: "任务编号", dataIndex: "id" }, { title: "来源", dataIndex: "trigger", render: value => value === "EVENT" ? "审批事件" : "财务重试" },
          { title: "读取结果", dataIndex: "state", render: value => jobStateLabels[value] || value }, { title: "尝试次数", dataIndex: "attempt_count" },
          { title: "最近尝试", dataIndex: "last_attempt_at", render: formatDateTime }, { title: "下次尝试", dataIndex: "next_attempt_at", render: formatDateTime }, { title: "完成时间", dataIndex: "completed_at", render: formatDateTime },
          { title: "原因", dataIndex: "error_code", render: value => value ? sourceDiagnostic(value) : "—" },
        ]} />
      </section> }]} />
    </Space>}
  </ObjectDetailPage>;
}
