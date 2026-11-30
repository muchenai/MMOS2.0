import { ApprovalReadHistory } from "./ApprovalReadHistory";
import { canOpenOriginal } from "../../shared/finance/fieldAccess";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ObjectDetailPage } from "@mmos/ui";
import { Alert, Button, Collapse, Space, Table, Typography } from "antd";
import type { Capabilities } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { financeReturnTo } from "../../shared/navigation/financeNavigation";
import { canGroupFinanceApprovals, canReadFinanceApprovals } from "./access";
import { financeApprovalApi, type FinanceApprovalDetail } from "./api";
import { financeApprovalBase, financeApprovalSectionPath, financeApprovalSections, sourceDiagnostic } from "./presentation";
import { ExpenseLoanOffsets } from "./ExpenseLoanOffsets";
import { ApprovalDetailSections } from "./ApprovalDetailSections";
import { ApprovalSourceContent } from "./ApprovalSourceContent";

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

export function FinanceApprovalRecordPage({ path, recordId, capabilities, navigate }: { path: string; recordId: number; capabilities: Capabilities; navigate: (path: string, options?: { replace?: boolean }) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => financeApprovalApi.detail(recordId, signal), [recordId]), { refreshOnPermissionsChanged: true });
  const [queued, setQueued] = useState(false);
  const row = state.data;
  const grouped = canGroupFinanceApprovals(capabilities);
  // Read history and Feishu coordinates are diagnostics for whoever may trigger a re-read;
  // failure and pending notices above stay visible to every viewer.
  const diagnostics = canReadFinanceApprovals(capabilities);
  const attachments = row?.attachments.filter(attachment => canOpenOriginal(attachment.field_access, "attachments")).map((attachment, index) => ({ ...attachment, index, key: `${attachment.source_field_id}:${index}` })) ?? [];
  const recordSection = grouped && row?.field_access?.approval_type?.read === "full" ? financeApprovalSectionPath(row.approval_type) : financeApprovalBase;
  useEffect(() => {
    if (!row) return;
    const canonical = `${recordSection}/records/${recordId}`;
    if (path !== canonical) navigate(canonical + window.location.search + window.location.hash, { replace: true });
  }, [row, path, recordId, recordSection, navigate]);
  return <ObjectDetailPage title="审批详情" back={{ label: "返回审批列表", onClick: () => navigate(financeReturnTo(recordSection, [financeApprovalBase, ...(grouped ? financeApprovalSections.map(section => financeApprovalSectionPath(section.type)) : [])])) }}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <Space orientation="vertical" size="large" style={{ width: "100%" }}>
      {row.read_status === "FAILED" && <Alert showIcon type="warning" title={row.last_success_at ? "本次读取失败，保留上次成功内容。" : "本次读取失败，尚无成功读取内容。"} description={sourceDiagnostic(row.failure_reason)} />}
      {row.read_status === "PENDING" && <Alert showIcon type="info" title={row.last_success_at ? "本次读取尚未完成；已有成功内容继续保留。" : "本次读取尚未完成，尚无成功读取内容。"} />}
      {queued && <Alert showIcon type="info" title="读取任务已提交，请刷新查看处理结果。" />}
      <ApprovalDetailSections row={row} />
      {row.approval_type === "EXPENSE_CLAIM" && row.field_access?.approved_amount?.read === "full" && row.field_access?.paid_amount?.read === "full" && <ExpenseLoanOffsets key={`${row.id}:${row.version}`} expenseId={row.id} onChanged={state.reload} deny={state.deny} />}
      <Space wrap><Button onClick={() => { setQueued(false); state.reload(); }}>刷新</Button>{row.can_retry && diagnostics && <RetryRead key={`${row.id}:${row.version}`} record={row} onQueued={() => { setQueued(true); state.reload(); }} deny={state.deny} />}</Space>
      <section aria-label="原申请内容"><Typography.Title level={4}>原申请内容</Typography.Title><ApprovalSourceContent row={row} /></section>
      <section aria-label="附件"><Typography.Title level={4}>附件</Typography.Title>
        <Table rowKey="key" dataSource={attachments} pagination={false} scroll={{ x: 600 }} locale={{ emptyText: "暂无附件" }} columns={[
          { title: "附件名称", dataIndex: "name", render: value => value || "未提供" },
          { title: "访问状态", dataIndex: "status", render: value => value === "CONTROLLED" ? "受控下载" : "暂不可访问" }, { title: "原因", dataIndex: "reason", render: value => value || "—" },
          { title: "操作", render: (_, attachment) => attachment.status === "CONTROLLED" && attachment.download_path ? <Space wrap>
            <AttachmentDownload key={`${row.id}:${row.version}:${attachment.index}`} recordId={row.id} index={attachment.index} deny={state.deny} />
          </Space> : "—" },
        ]} />
      </section>
      {diagnostics && <Collapse items={[{ key: "sync", label: "读取记录与技术信息", children: <section aria-label="读取任务记录">
        <ApprovalReadHistory row={row} attachments={attachments.map(attachment => ({ key: attachment.key, name: attachment.name || "未提供", fieldId: attachment.source_field_id, reference: attachment.source_reference }))} />
      </section> }]} />}
    </Space>}
  </ObjectDetailPage>;
}
