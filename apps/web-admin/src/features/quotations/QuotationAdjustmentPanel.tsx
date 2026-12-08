import { DateInput, reasonTextAreaProps } from "@mmos/ui";
import { canEditField } from "../../shared/finance/fieldAccess";
import type { FinancialResolutionContext } from "./resolutionContext";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, InputNumber, Pagination, Select, Space, Table, Tag } from "antd";
import { CommercialDetail } from "@mmos/ui";
import { ApiError, type Schema } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { safeLink } from "../projects/fieldDefinitions";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { amendmentApi } from "./amendmentApi";
import { BankAccountField } from "../banking/BankAccountField";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { useClampPage, usePersistedEntityState } from "../../shared/navigation/usePersistedState";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";

const status: Record<string, string> = { OPEN: "差额待处理", RESOLVED: "已核实完成", SUPERSEDED: "已由后续调整替代" };
const methods = { RECONCILE: "核实票款已匹配", REFUND: "实际退款", TRANSFER_ADVANCE: "转其他项目预收" };
type Adjustment = Schema["QuotationAdjustmentOut"];
export function QuotationAdjustmentPage({ projectId, navigate }: { projectId: number; navigate: (path: string) => void }) {
  return <CommercialDetail title="报价财务差额" onBack={() => navigate(`/quotations/${projectId}`)}><QuotationAdjustmentPanel projectId={projectId} /></CommercialDetail>;
}
function normalizeAdjustmentState(raw: unknown, fallback: { page: number }): { page: number } {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fallback;
  const page = (raw as { page?: unknown }).page;
  return { page: typeof page === "number" && Number.isInteger(page) && page >= 1 ? page : 1 };
}

export function QuotationAdjustmentPanel(props: { projectId: number; onDenied?: (error: Error) => void; onChanged?: () => void }) {
  return <QuotationAdjustmentPanelContent key={props.projectId} {...props} />;
}

function QuotationAdjustmentPanelContent({ projectId, onDenied, onChanged }: { projectId: number; onDenied?: (error: Error) => void; onChanged?: () => void }) {
  const [panelState, setPanelState] = usePersistedEntityState<{ page: number }>(
    "detail.quotationAdjustments",
    projectId,
    { page: 1 },
    { normalize: normalizeAdjustmentState },
  );
  const { page } = panelState;
  const setPage = useCallback(
    (nextPage: number) => setPanelState({ page: nextPage }),
    [setPanelState],
  );
  const [selected, setSelected] = useState<number>();
  const state = useResource(useCallback(async (signal: AbortSignal) => { try { return await amendmentApi.adjustments(projectId, (page - 1) * 20, signal); } catch (e) { if (!signal.aborted && e instanceof ApiError && [401, 403, 404].includes(e.status)) onDenied?.(e); throw e; } }, [projectId, page, onDenied]), { refreshOnPermissionsChanged: true });
  useClampPage(state.data?.count, page, 20, setPage);
  const { deny: denyState } = state;
  const deny = useCallback((e: Error) => { denyState(e); onDenied?.(e); }, [denyState, onDenied]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <section aria-label="报价财务差额"><h2>报价财务差额</h2>
    <Table<Adjustment> rowKey="id" size="small" scroll={{ x: 1100 }} dataSource={state.data.items} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: p => { setSelected(undefined); setPage(p); } }} columns={[
      { title: "验收批次", dataIndex: "batch_id" }, { title: "状态", dataIndex: "status", render: v => <Tag>{status[v] ?? "未知状态"}</Tag> },
      ...([["target_amount", "当前目标（CNY）"], ["invoiced_amount", "当前有效开票（CNY）"], ["received_amount", "当前已分配收款（CNY）"], ["invoice_difference", "开票差额（CNY）"], ["receipt_difference", "收款差额（CNY）"]] as const).map(([key, title]) => ({ title, dataIndex: key, align: "right" as const, render: (v: string | null) => v == null ? "无查看权限" : key === "invoice_difference" ? <>{v} {Number(v) < 0 ? "待减票" : Number(v) > 0 ? "待补开" : ""}</> : key === "receipt_difference" ? <>{v} {Number(v) < 0 ? "多收待处理" : Number(v) > 0 ? "待补收" : ""}</> : v })),
      { title: "操作", width: 150, render: (_, row) => row.can_resolve && <Button onClick={() => setSelected(row.id)}>登记差额处理</Button> },
    ]} expandable={{ expandedRowRender: row => <><Table rowKey="id" size="small" pagination={false} scroll={{ x: 720 }} dataSource={row.resolutions} columns={[{ title: "处理时间", dataIndex: "created_at", render: formatDateTime }, { title: "方式", dataIndex: "method", render: (v: string) => methods[v as keyof typeof methods] ?? "未知方式" }, { title: "实际处理金额（CNY）", dataIndex: "amount" }, { title: "凭证编号", dataIndex: "reference" }, { title: "说明", dataIndex: "reason" }, { title: "凭证", dataIndex: "evidence_url", render: (v: string) => safeLink(v) ? <a href={v} target="_blank" rel="noreferrer">查看凭证</a> : "—" }]} /></> }} />
    {selected && <ResolutionContext key={selected} id={selected} onCancel={() => setSelected(undefined)} onChanged={() => { setSelected(undefined); state.reload(); onChanged?.(); }} onDenied={deny} />}
  </section>;
}
function ResolutionContext({ id, onChanged, onCancel, onDenied }: { id: number; onChanged: () => void; onCancel: () => void; onDenied: (error: Error) => void }) {
  const [query, setQuery] = useState({ search: "", page: 1 });
  const state = useResource(useCallback(async (signal: AbortSignal) => { try { return await amendmentApi.resolutionContext(id, query.search, (query.page - 1) * 20, signal); } catch (e) { if (!signal.aborted && e instanceof ApiError && [401, 403, 404].includes(e.status)) onDenied(e); throw e; } }, [id, query, onDenied]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  return <section className="stage-detail-section" aria-label="登记差额处理"><h2>登记差额处理</h2>{state.data ? <ResolutionForm context={state.data} loading={state.loading} onChanged={onChanged} onDenied={onDenied} refresh={state.reload} onCancel={onCancel} search={<><ControlledSearchInput aria-label="搜索同客户目标项目" placeholder="搜索同客户目标项目名称或编号" value={query.search} onSearch={search => setQuery({ search, page: 1 })} /><Pagination current={query.page} pageSize={20} showSizeChanger={false} total={Math.max(state.data.receipt_count, state.data.transfer_project_count)} onChange={page => setQuery({ ...query, page })} /></>} /> : <ResourceState error={state.error} reload={state.reload} />}</section>;
}
function ResolutionForm({ context, loading, onChanged, onDenied, refresh, onCancel, search }: { context: FinancialResolutionContext; loading: boolean; onChanged: () => void; onDenied: (e: Error) => void; refresh: () => void; onCancel: () => void; search: React.ReactNode }) {
  const [form] = Form.useForm<Schema["QuotationAdjustmentResolve"]>();
  const availableMethods = context.available_methods ?? [];
  const method = Form.useWatch("method", form) ?? availableMethods[0];
  const [receipt, setReceipt] = useState<Schema["FinanceQuotationAdjustmentReceiptOption"]>();
  const [project, setProject] = useState<Schema["QuotationTransferProjectOption"]>();
  const retry = useRef<{ content: string; key: string } | undefined>(undefined);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    const invalidate = () => { active.current = false; };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
    return () => { active.current = false; window.removeEventListener(PERMISSIONS_CHANGED_EVENT, invalidate); };
  }, []);
  const mutation = useMutation(onDenied);
  const row = context.adjustment;
  const available = context.receipts.find(r => r.id === receipt?.id) ?? receipt;
  const submit = async () => {
    if (mutation.pending || loading || !row.can_resolve) return;
    let fields: Schema["QuotationAdjustmentResolve"];
    try { fields = await form.validateFields(); } catch { return; }
    if (!active.current || !availableMethods.includes(fields.method)) return;
    if (fields.method !== "RECONCILE" && (!canEditField(context.field_access, "resolution_receipt") || !context.receipts.some(option => option.id === fields.receipt_id && canEditField(option.field_access, "resolution_receipt")))) return;
    const [whole, fraction = ""] = String(fields.amount).split(".");
    const body = { ...fields, bank_account_id: method === "REFUND" ? fields.bank_account_id : undefined, business_date: method === "REFUND" ? fields.business_date : undefined, version: row.version, amount: method === "RECONCILE" ? "0.00" : `${whole}.${fraction.padEnd(2, "0")}`, receipt_id: method === "RECONCILE" ? null : fields.receipt_id, target_project_id: method === "TRANSFER_ADVANCE" ? fields.target_project_id : null, reason: fields.reason.trim(), reference: fields.reference.trim(), evidence_url: fields.evidence_url.trim() };
    const content = JSON.stringify(body);
    if (retry.current?.content !== content) retry.current = { content, key: createIdempotencyKey() };
    const key = retry.current.key;
    void mutation.run(async () => { try { return await amendmentApi.resolve(row.id, { ...body, idempotency_key: key }); } catch (e) { if (e instanceof ApiError && e.status === 409) refresh(); throw e; } }, onChanged);
  };
  if (!row.can_resolve || !availableMethods.length || !["resolution_method", "resolution_reference", "resolution_reason", "resolution_evidence_url"].every(key => canEditField(context.field_access, key))) return <Alert type="info" title="当前不可登记处理，请刷新差额列表。" />;
  return <>{mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}<Form form={form} layout="vertical" initialValues={{ method: availableMethods[0], business_date: new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai" }).format(new Date()) }} disabled={mutation.pending || loading}>
    <Form.Item name="method" label="处理方式"><Select options={Object.entries(methods).filter(([value]) => availableMethods.includes(value as keyof typeof methods)).map(([value, label]) => ({ value, label }))} /></Form.Item>
    {method !== "RECONCILE" && <><p>可处理上限 {context.max_outgoing_amount ?? "无权限"} CNY；所选流水原始金额 {available?.amount ?? "—"} CNY，当前可用 {available?.available_amount ?? "—"} CNY。实际额度取两者较小值，服务器最终校验。</p>{search}<div className="quotation-form-grid">
      <Form.Item name="receipt_id" label="原收款流水" rules={[{ required: true, message: "请选择原收款流水" }]}><Select optionFilterProp="label" options={[...(receipt && !context.receipts.some(r => r.id === receipt.id) ? [receipt] : []), ...context.receipts].map(r => ({ value: r.id, label: `${r.reference} · 可用 ${r.available_amount} CNY` }))} onChange={id => setReceipt(context.receipts.find(r => r.id === id))} /></Form.Item>
      <Form.Item name="amount" label="处理金额（CNY）" rules={[{ validator: (_, value: unknown) => /^\d{1,16}(?:\.\d{1,2})?$/.test(String(value)) && /[1-9]/.test(String(value)) ? Promise.resolve() : Promise.reject(new Error("金额须大于零，最多两位小数")) }]}><InputNumber stringMode controls={false} style={{ width: "100%" }} /></Form.Item>
      {method === "REFUND" && <BankAccountField disabled={mutation.pending || loading} />}
      {method === "REFUND" && <Form.Item name="business_date" label="实际退款日期" rules={[{ required: true, message: "请选择实际退款日期" }]}><DateInput /></Form.Item>}
      {method === "TRANSFER_ADVANCE" && <Form.Item name="target_project_id" label="同客户目标项目" rules={[{ required: true, message: "请选择目标项目" }]}><Select options={[...(project && !context.transfer_projects.some(p => p.id === project.id) ? [project] : []), ...context.transfer_projects].map(p => ({ value: p.id, label: `${p.project_code} · ${p.project_name}` }))} onChange={id => setProject(context.transfer_projects.find(p => p.id === id))} /></Form.Item>}
    </div></>}
    {method === "RECONCILE" && <p>仅核实，无资金流（0.00 CNY）</p>}
    <div className="quotation-form-grid"><Form.Item name="evidence_url" label="凭证链接" rules={[{ required: true, whitespace: true, message: "请填写凭证链接" }, { validator: (_, v: string) => !v || safeLink(v.trim()) ? Promise.resolve() : Promise.reject(new Error("请填写有效的 HTTP(S) 链接")) }]}><Input maxLength={2000} /></Form.Item><Form.Item name="reference" label="处理凭证编号" rules={[{ required: true, whitespace: true, message: "请填写处理凭证编号" }]}><Input maxLength={120} /></Form.Item><Form.Item className="quotation-form-wide" name="reason" label="处理说明" rules={[{ required: true, whitespace: true, message: "请填写处理说明" }]}><Input.TextArea rows={3} {...reasonTextAreaProps} /></Form.Item></div>
    <Space wrap><Button type="primary" loading={mutation.pending} disabled={mutation.pending || loading} onClick={() => void submit()}>保存处理凭证</Button><Button disabled={mutation.pending} onClick={onCancel}>取消处理</Button></Space>
  </Form></>;
}
