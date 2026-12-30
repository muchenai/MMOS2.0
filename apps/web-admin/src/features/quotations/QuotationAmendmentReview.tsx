import { reasonTextAreaProps } from "@mmos/ui";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { useCallback, useState } from "react";
import { Alert, Button, Form, Input, Space, Table } from "antd";
import { CommercialDetail, ReviewWorkspace } from "@mmos/ui";
import { ApiError, type Schema } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { formatUnitPrice } from "../../shared/presentation/formatUnitPrice";
import { safeLink } from "../projects/fieldDefinitions";
import { refreshTodos } from "../todos/api";
import { amendmentApi } from "./amendmentApi";
import { useClampPage } from "../../shared/navigation/usePersistedState";

const amendmentStatus: Record<string, string> = { SUBMITTED: "待审核", APPLIED: "已生效", RETURNED: "已退回", WITHDRAWN: "已撤回", TERMINATED: "已终止" };
const fields = [["pricing_method", "计价方式"], ["unit_price", "单价（CNY）"], ["project_plan", "项目计划"], ["theoretical_output", "理论产值"], ["profit_url", "利润测算链接"], ["profit_file_id", "利润附件"]] as const;
function snapshotValue(key: string, value: unknown) {
  if (key === "unit_price" && (typeof value === "string" || typeof value === "number")) return formatUnitPrice(value);
  if (key === "profit_url" && typeof value === "string" && safeLink(value)) return <a href={value} target="_blank" rel="noreferrer">查看测算表</a>;
  if (key === "profit_file_id" && typeof value === "number") return <FilePreviewLink fileId={value} label={`附件 #${value}`} />;
  return value == null || value === "" ? "—" : String(value);
}
export function AmendmentComparison({ before, after, history }: Pick<Schema["QuotationAmendmentPreview"], "before" | "after" | "history">) {
  return <><div className="amendment-comparison" role="table" aria-label="报价修改前后对比"><div className="amendment-compare-heading" role="row"><span role="columnheader">字段</span><span role="columnheader">修改前</span><span role="columnheader">拟修改后</span></div>{fields.map(([key, label]) => <div role="row" key={key}><strong role="rowheader">{label}</strong><div role="cell"><small>修改前</small>{snapshotValue(key, before[key])}</div><div role="cell"><small>拟修改后</small>{snapshotValue(key, after[key])}</div></div>)}</div>
    {history.length > 0 && <section className="stage-detail-section"><h2>历史金额影响（CNY）</h2><p>差额待处理，尚未开票或退款。</p><Table<Schema["QuotationHistoryImpact"]> rowKey="batch_id" size="small" pagination={false} scroll={{ x: 1100 }} dataSource={history} columns={[
      { title: "批次", dataIndex: "title", width: 160 }, ...([["amount", "原金额"], ["target_amount", "目标金额"], ["difference", "金额差额"], ["invoiced_amount", "原已开票"], ["received_amount", "原已核销"], ["invoice_difference", "开票差额"], ["receipt_difference", "收款差额"]] as const).map(([key, title]) => ({ title, dataIndex: key, align: "right" as const, render: (v: string | null) => v ?? "无查看权限" })),
    ]} /></section>}</>;
}
export function AmendmentDecision({ amendment, onChanged, onDenied, submitReview, canReview = true }: { amendment: Schema["QuotationAmendmentOut"]; onChanged: () => void; onDenied: (error: Error) => void; submitReview?: (body: Schema["QuotationAmendmentReview"]) => Promise<unknown>; canReview?: boolean }) {
  const [reason, setReason] = useState("");
  const [validation, setValidation] = useState("");
  const mutation = useMutation(onDenied);
  const act = (decision: "APPROVE" | "RETURN" | "WITHDRAW") => {
    if (decision === "WITHDRAW" ? !amendment.capabilities.can_withdraw : !(canReview && amendment.capabilities.can_review)) return;
    if (decision !== "APPROVE" && !reason.trim()) { setValidation("请填写处理原因"); return; }
    void mutation.run(() => decision === "WITHDRAW" ? amendmentApi.withdraw(amendment.id, { version: amendment.version, reason: reason.trim() }) : (submitReview ?? (body => amendmentApi.review(amendment.id, body)))({ version: amendment.version, decision, reason: reason.trim() }), () => { refreshTodos(); onChanged(); });
  };
  const review = canReview && amendment.capabilities.can_review;
  return <section aria-label="报价修改处理"><h2>报价修改处理</h2>{mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}{review || amendment.capabilities.can_withdraw ? <><Form layout="vertical"><Form.Item label="处理原因" htmlFor={`amendment-reason-${amendment.id}`} validateStatus={validation ? "error" : undefined} help={validation || "退回或撤回时必填。"}><Input.TextArea id={`amendment-reason-${amendment.id}`} value={reason} {...reasonTextAreaProps} rows={3} disabled={mutation.pending} onChange={e => { setReason(e.target.value); setValidation(""); }} /></Form.Item></Form><Space wrap>{review && <><Button type="primary" disabled={mutation.pending} loading={mutation.pending} onClick={() => act("APPROVE")}>通过修改并生效</Button><Button danger disabled={mutation.pending} onClick={() => act("RETURN")}>退回修改</Button></>}{amendment.capabilities.can_withdraw && <Button disabled={mutation.pending} onClick={() => act("WITHDRAW")}>撤回修改申请</Button>}</Space></> : <p>当前仅可查看此修改记录。</p>}</section>;
}
export function QuotationAmendmentReview({ projectId, amendmentId, navigate }: { projectId: number; amendmentId: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback(async (signal: AbortSignal) => { const row = await amendmentApi.detail(amendmentId, signal); if (row.project_id !== projectId) throw new ApiError(404, "修改记录与项目不匹配"); return row; }, [projectId, amendmentId]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <CommercialDetail title="报价修改记录" onBack={() => navigate(`/quotations/${projectId}`)}><ResourceState error={state.error} reload={state.reload} /></CommercialDetail>;
  const row = state.data;
  return <ReviewWorkspace description="" title="报价修改记录" back={{ label: "返回项目报价", onClick: () => navigate(`/quotations/${projectId}`) }} status={<span>{amendmentStatus[row.status] ?? "未知状态"}</span>} metadata={[{ key: "created", label: "申请时间", value: formatDateTime(row.created_at) }, { key: "decided", label: "处理时间", value: formatDateTime(row.decided_at) }]} decision={<AmendmentDecision key={row.version} amendment={row} onChanged={state.reload} onDenied={state.deny} />} history={<p>{row.review_reason || "暂无审核意见"}</p>}><Alert type="info" showIcon title={row.status === "SUBMITTED" ? "修改尚待审核，当前有效报价保持不变。" : `此修改${amendmentStatus[row.status] ?? "已处理"}，原签单审核记录另行保留。`} /><section className="stage-detail-section"><h2>修改原因</h2><p className="quotation-multiline">{row.reason}</p></section><AmendmentComparison before={row.before} after={row.after} history={row.history} /></ReviewWorkspace>;
}
export function QuotationAmendmentRecords({
  projectId,
  page: controlledPage,
  onPageChange,
  navigate,
  onDenied,
}: {
  projectId: number;
  page?: number;
  onPageChange?: (page: number) => void;
  navigate?: (path: string) => void;
  onDenied: (error: Error) => void;
}) {
  const [localPage, setLocalPage] = useState(1);
  const page = controlledPage ?? localPage;
  const setPage = onPageChange ?? setLocalPage;
  const state = useResource(useCallback(async (signal: AbortSignal) => { try { return await amendmentApi.list(projectId, (page - 1) * 20, signal); } catch (e) { if (!signal.aborted && e instanceof ApiError && [401, 403, 404].includes(e.status)) onDenied(e); throw e; } }, [projectId, page, onDenied]), { refreshOnPermissionsChanged: true });
  useClampPage(state.data?.count, page, 20, setPage);
  return state.data ? <Table rowKey="id" size="small" dataSource={state.data.items} scroll={{ x: 640 }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[{ title: "申请时间", dataIndex: "created_at", render: formatDateTime }, { title: "状态", dataIndex: "status", render: v => amendmentStatus[v] ?? "未知状态" }, { title: "修改原因", dataIndex: "reason" }, { title: "操作", render: (_, row) => navigate && <Button type="link" onClick={() => navigate(`/quotations/${projectId}/amendments/${row.id}`)}>查看修改</Button> }]} /> : <ResourceState error={state.error} reload={state.reload} />;
}
