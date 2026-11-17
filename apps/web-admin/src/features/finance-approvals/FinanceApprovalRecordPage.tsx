import { canOpenOriginal } from "../../shared/finance/fieldAccess";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ObjectDetailPage } from "@mmos/ui";
import { Alert, Button, Collapse, Descriptions, Space, Table, Typography } from "antd";
import type { Capabilities } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { financeReturnTo } from "../../shared/navigation/financeNavigation";
import { canGroupFinanceApprovals, canReadFinanceApprovals } from "./access";
import { financeApprovalApi, type FinanceApprovalDetail } from "./api";
import { financeApprovalBase, financeApprovalSectionPath, financeApprovalSections, sourceDiagnostic } from "./presentation";
import { ExpenseLoanOffsets } from "./ExpenseLoanOffsets";
import { ApprovalDetailSections } from "./ApprovalDetailSections";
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
  const grouped = canGroupFinanceApprovals(capabilities);
  const recordSection = grouped && row?.field_access?.approval_type?.read === "full" ? financeApprovalSectionPath(row.approval_type) : financeApprovalBase;
  useEffect(() => {
    if (!row) return;
    const canonical = `${recordSection}/records/${recordId}`;
    if (path !== canonical) navigate(canonical + window.location.search + window.location.hash, { replace: true });
  }, [row, path, recordId, recordSection, navigate]);
  return <ObjectDetailPage title="财务审批详情" back={{ label: "返回审批列表", onClick: () => navigate(financeReturnTo(recordSection, [financeApprovalBase, ...(grouped ? financeApprovalSections.map(section => financeApprovalSectionPath(section.type)) : [])])) }}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation="vertical" size="large" style={{ width: "100%" }}>
      {row.read_status === "FAILED" && <Alert showIcon type="warning" title={row.last_success_at ? "本次读取失败，保留上次成功内容。" : "本次读取失败，尚无成功读取内容。"} description={sourceDiagnostic(row.failure_reason)} />}
      {row.read_status === "PENDING" && <Alert showIcon type="info" title={row.last_success_at ? "本次读取尚未完成；已有成功内容继续保留。" : "本次读取尚未完成，尚无成功读取内容。"} />}
      {queued && <Alert showIcon type="info" title="读取任务已提交，请刷新查看处理结果。" />}
      <ApprovalDetailSections row={row} />
      {row.approval_type === "EXPENSE_CLAIM" && row.field_access?.approved_amount?.read === "full" && row.field_access?.paid_amount?.read === "full" && <ExpenseLoanOffsets key={`${row.id}:${row.version}`} expenseId={row.id} onChanged={state.reload} deny={state.deny} />}
      <Space wrap><Button onClick={() => { setQueued(false); state.reload(); }}>刷新</Button>{row.can_retry && canReadFinanceApprovals(capabilities) && <RetryRead key={`${row.id}:${row.version}`} record={row} onQueued={() => { setQueued(true); state.reload(); }} deny={state.deny} />}</Space>
      <section aria-label="原申请内容"><Typography.Title level={4}>原申请内容</Typography.Title><SourceApplication application={{ ...row.application, serial_number: null, requested_amount: null, reason: !row.reason || row.reason === row.application.reason ? null : row.application.reason, payment_details: row.approval_type === "PROJECT_PAYMENT" ? [] : row.application.payment_details }} /></section>
      <section aria-label="来源附件"><Typography.Title level={4}>来源附件</Typography.Title>
        <Table rowKey="key" dataSource={row.attachments.filter(attachment => canOpenOriginal(attachment.field_access, "attachments")).map((attachment, index) => ({ ...attachment, index, key: `${attachment.source_field_id}:${index}` }))} pagination={false} scroll={{ x: 600 }} locale={{ emptyText: "暂无来源附件引用" }} expandable={{ expandedRowRender: attachment => <Descriptions size="small" column={1} items={[
          { key: "reference", label: "来源引用", children: <span style={{ overflowWrap: "anywhere" }}>{attachment.source_reference || "未提供"}</span> },
          { key: "field", label: "来源字段", children: attachment.source_field_id || "未提供" },
        ]} /> }} columns={[
          { title: "附件名称", dataIndex: "name", render: value => value || "未提供" },
          { title: "访问状态", dataIndex: "status", render: value => value === "CONTROLLED" ? "受控下载" : "暂不可访问" }, { title: "原因", dataIndex: "reason", render: value => value || "—" },
          { title: "操作", render: (_, attachment) => attachment.status === "CONTROLLED" && attachment.download_path ? <Space wrap>
            <AttachmentDownload key={`${row.id}:${row.version}:${attachment.index}`} recordId={row.id} index={attachment.index} deny={state.deny} />
          </Space> : "—" },
        ]} />
      </section>
      <Collapse items={[{ key: "sync", label: "同步记录与来源信息", children: <section aria-label="读取任务记录">
        <ApprovalDetailSections row={row} technical />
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
