import { reasonTextAreaProps } from "@mmos/ui";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Form, Input, InputNumber, Select, Space, Table, Typography } from "antd";
import { CommercialDetail } from "@mmos/ui";
import { ApiError, type Schema } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { pricingMethods, safeLink } from "../projects/fieldDefinitions";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatUnitPrice } from "../../shared/presentation/formatUnitPrice";
import { refreshTodos } from "../todos/api";
import { amendmentApi } from "./amendmentApi";
import { AmendmentComparison } from "./QuotationAmendmentReview";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { QuotationPolicyNotice } from "../approval-routing/QuotationPolicyNotice";

type Draft = Omit<Schema["QuotationAmendmentPreviewInput"], "version" | "history">;
type Selection = { title: string; original: string; target: string };
export function QuotationAmendmentPage({ projectId, navigate }: { projectId: number; navigate: (path: string, options?: { replace?: boolean }) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => amendmentApi.context(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  return <div className="quotation-entry-page"><CommercialDetail title="修改已通过报价" onBack={() => navigate(`/quotations/${projectId}`)}>{state.data ? <AmendmentForm context={state.data} onDenied={state.deny} refreshBase={state.reload} refreshing={state.loading} navigate={navigate} /> : <ResourceState error={state.error} reload={state.reload} />}</CommercialDetail></div>;
}
function AmendmentForm({ context, onDenied, refreshBase, refreshing, navigate }: { context: Schema["QuotationAmendmentContext"]; onDenied: (error: Error) => void; refreshBase: () => void; refreshing: boolean; navigate: (path: string, options?: { replace?: boolean }) => void }) {
  const quote = context.quotation;
  const caps = context.capabilities;
  const [form] = Form.useForm<Draft>();
  const [file, setFile] = useState<number | null>(quote.profit_file_id);
  const [uploading, setUploading] = useState(false);
  const [selected, setSelected] = useState<Record<number, Selection>>({});
  const [preview, setPreview] = useState<Schema["QuotationAmendmentPreview"]>();
  const [previewing, setPreviewing] = useState(false);
  const [error, setError] = useState<Error>();
  const generation = useRef(0);
  const active = useRef(true);
  const submission = useRef<{ content: string; key: string } | undefined>(undefined);
  const mutation = useMutation(onDenied);
  const invalidate = () => { generation.current++; setPreview(undefined); };
  useEffect(() => {
    active.current = true;
    const invalidateAuthority = () => { active.current = false; generation.current++; };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, invalidateAuthority);
    return () => { invalidateAuthority(); window.removeEventListener(PERMISSIONS_CHANGED_EVENT, invalidateAuthority); };
  }, []);
  const writable = (caps.can_request || caps.can_apply) && !context.pending_amendment_id;
  async function payload(): Promise<Schema["QuotationAmendmentPreviewInput"]> {
    const fields = await form.validateFields();
    if (Object.values(selected).some(row => !/^(?:0|[1-9]\d{0,15})(?:\.\d{1,2})?$/.test(row.target))) throw new Error("历史目标金额须非负，最多两位小数");
    return { ...fields, unit_price: String(fields.unit_price), version: quote.version, reason: fields.reason.trim(), profit_url: fields.profit_url?.trim() || "", profit_file_id: fields.profit_url?.trim() ? null : file, project_plan: fields.project_plan || "", theoretical_output: fields.theoretical_output || "", history: Object.entries(selected).map(([id, row]) => ({ batch_id: Number(id), target_amount: row.target })) };
  }
  async function previewImpact() {
    if (!writable || previewing || mutation.pending || uploading || refreshing) return;
    const token = generation.current;
    setError(undefined);
    try {
      const body = await payload();
      if (token !== generation.current || !active.current) return;
      setPreviewing(true);
      const response = await amendmentApi.preview(quote.project_id, body);
      if (active.current && token === generation.current) setPreview(response);
    } catch (e) {
      if (!active.current) return;
      if (e instanceof ApiError && [401, 403, 404].includes(e.status)) { onDenied(e); return; }
      if (token !== generation.current) return;
      if (e instanceof Error) { setError(e); if (e instanceof ApiError && e.status === 409) { invalidate(); refreshBase(); } }
    } finally { if (active.current) setPreviewing(false); }
  }
  async function submit(direct: boolean) {
    if (!preview || !writable || mutation.pending || uploading || refreshing || (direct ? !caps.can_apply : !caps.can_request)) return;
    const token = generation.current;
    const fingerprint = preview.fingerprint;
    let body: Schema["QuotationAmendmentPreviewInput"];
    try { body = await payload(); } catch { return; }
    if (token !== generation.current || !active.current) return;
    const content = JSON.stringify({ ...body, direct, preview_fingerprint: fingerprint });
    if (submission.current?.content !== content) submission.current = { content, key: createIdempotencyKey() };
    const key = submission.current.key;
    void mutation.run(async () => {
      try { return await amendmentApi.submit(quote.project_id, { ...body, direct, preview_fingerprint: fingerprint, idempotency_key: key }); }
      catch (e) { if (e instanceof ApiError && e.status === 409) { invalidate(); refreshBase(); } throw e; }
    }, row => { refreshTodos(); navigate(`/quotations/${quote.project_id}/amendments/${row.id}`, { replace: true }); });
  }
  const initialUnitPrice = quote.unit_price == null || String(quote.unit_price).trim() === "" ? "" : formatUnitPrice(quote.unit_price);
  return <><Typography.Title level={3}>{quote.project_name}</Typography.Title><p className="quotation-entry-project">{quote.project_code} · 单价 {formatUnitPrice(quote.unit_price)} CNY</p>
    <QuotationPolicyNotice policy={caps.submission_policy} />
    {context.pending_amendment_id && <Alert type="info" showIcon title="已有待审核修改，当前有效报价保持不变。" action={<Button onClick={() => navigate(`/quotations/${quote.project_id}/amendments/${context.pending_amendment_id}`)}>查看待审修改</Button>} />}
    {!writable ? <Alert type="info" showIcon title="当前报价不可修改，仅展示有效报价。" /> : <>
      <Alert type="info" showIcon title={caps.can_apply ? "保存后立即生效，原签单及票款保留。" : "审核通过后生效。"} />
      <Form form={form} layout="vertical" disabled={mutation.pending || uploading || refreshing} onValuesChange={invalidate} initialValues={{ pricing_method: quote.pricing_method, unit_price: initialUnitPrice, project_plan: quote.project_plan, theoretical_output: quote.theoretical_output, profit_url: quote.profit_url, reason: "" }}>
        <section className="stage-detail-section"><h2>拟修改报价</h2><div className="quotation-form-grid">
          <Form.Item name="pricing_method" label="拟修改计价方式" rules={[{ required: true, message: "请选择计价方式" }]}><Select options={pricingMethods.map(value => ({ value, label: value }))} /></Form.Item>
          <Form.Item name="unit_price" label="拟修改单价" extra="CNY，最多六位小数" rules={[{ validator: (_, v: unknown) => /^(?:0|[1-9]\d{0,11})(?:\.\d{1,6})?$/.test(String(v)) && /[1-9]/.test(String(v)) ? Promise.resolve() : Promise.reject(new Error("单价须为正数，最多六位小数、十二位整数")) }]}><InputNumber stringMode controls={false} style={{ width: "100%" }} /></Form.Item>
          <Form.Item name="project_plan" label="项目计划" className="quotation-form-wide"><Input.TextArea autoSize={{ minRows: 3, maxRows: 10 }} maxLength={20000} /></Form.Item>
          <Form.Item name="theoretical_output" label="理论产值"><Input.TextArea autoSize={{ minRows: 2, maxRows: 8 }} maxLength={20000} /></Form.Item>
          <Form.Item name="profit_url" label="利润测算链接" rules={[{ validator: (_, v: string) => !v?.trim() || safeLink(v.trim()) ? Promise.resolve() : Promise.reject(new Error("请填写有效的 HTTP(S) 链接")) }]}><Input maxLength={2000} onChange={e => { if (e.target.value.trim()) setFile(null); }} /></Form.Item>
          <Form.Item label="利润测算附件" extra="附件与链接二选一，支持选择文件或粘贴截图"><ControlledFileUpload projectId={quote.project_id} purpose="PROFIT" value={file} defaultPasteTarget onPendingChange={setUploading} onDenied={onDenied} disabled={mutation.pending} onChange={id => { setFile(id); if (id != null) form.setFieldValue("profit_url", ""); invalidate(); }} /></Form.Item>
          <Form.Item name="reason" label="修改原因" className="quotation-form-wide" rules={[{ required: true, whitespace: true, message: "请填写修改原因" }]}><Input.TextArea rows={3} {...reasonTextAreaProps} /></Form.Item>
        </div></section>
      </Form>
      {caps.can_adjust_history && <HistoricalTargets projectId={quote.project_id} selected={selected} disabled={mutation.pending || refreshing} onChange={rows => { setSelected(rows); invalidate(); }} onDenied={onDenied} />}
      {(error || mutation.error) && <Alert type="error" showIcon title={(error || mutation.error)?.message} description={(error || mutation.error) instanceof ApiError && ((error || mutation.error) as ApiError).status === 409 ? "已刷新当前基准，已填写内容保留，请重新预览后提交。" : undefined} />}
      {preview && <section className="stage-detail-section" aria-label="修改影响预览"><h2>修改影响预览</h2><AmendmentComparison {...preview} /></section>}
      <Space wrap className="amendment-actions"><Button loading={previewing} disabled={mutation.pending || uploading || refreshing || previewing} onClick={() => void previewImpact()}>预览修改影响</Button>{caps.can_request && <Button type={caps.can_apply ? "default" : "primary"} disabled={!preview || mutation.pending || uploading || refreshing} loading={mutation.pending} onClick={() => void submit(false)}>提交修改审核</Button>}{caps.can_apply && <Button type="primary" disabled={!preview || mutation.pending || uploading || refreshing} loading={mutation.pending} onClick={() => void submit(true)}>保存并生效</Button>}</Space>
    </>}</>;
}
function HistoricalTargets({ projectId, selected, onChange, onDenied, disabled }: { projectId: number; selected: Record<number, Selection>; onChange: (rows: Record<number, Selection>) => void; onDenied: (error: Error) => void; disabled: boolean }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback(async (signal: AbortSignal) => { try { return await amendmentApi.candidates(projectId, (page - 1) * 20, signal); } catch (e) { if (!signal.aborted && e instanceof ApiError && [401, 403, 404].includes(e.status)) onDenied(e); throw e; } }, [projectId, page, onDenied]), { refreshOnPermissionsChanged: true });
  return <section className="stage-detail-section"><h2>历史批次目标金额（可选）</h2><p>逐笔填写目标金额，不按新旧单价比例推算。已选 {Object.keys(selected).length} / 100 笔，翻页保留选择。</p>{state.data ? <Table<Schema["QuotationHistoryCandidate"]> size="small" rowKey="batch_id" scroll={{ x: 660 }} dataSource={state.data.items} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
    { title: "选择", width: 64, render: (_, row) => <Checkbox aria-label={`调整${row.title}`} checked={!!selected[row.batch_id]} disabled={disabled || !row.selectable || (!selected[row.batch_id] && Object.keys(selected).length >= 100)} onChange={e => { const next = { ...selected }; if (e.target.checked) next[row.batch_id] = { title: row.title, original: row.amount, target: row.amount }; else delete next[row.batch_id]; onChange(next); }} /> },
    { title: "批次", dataIndex: "title" }, { title: "原金额（CNY）", dataIndex: "amount", align: "right" }, { title: "目标金额（CNY）", width: 180, render: (_, row) => selected[row.batch_id] ? <InputNumber aria-label={`${row.title}目标金额`} stringMode controls={false} disabled={disabled} value={selected[row.batch_id].target} onChange={value => onChange({ ...selected, [row.batch_id]: { ...selected[row.batch_id], target: value == null ? "" : String(value) } })} /> : row.blocked_reason || "未选择" },
  ]} /> : <ResourceState error={state.error} reload={state.reload} />}{Object.entries(selected).length > 0 && <ul className="amendment-selected">{Object.entries(selected).map(([id, row]) => <li key={id}>{row.title}：{row.original} → {row.target} CNY <Button type="link" disabled={disabled} onClick={() => { const next = { ...selected }; delete next[Number(id)]; onChange(next); }}>移除</Button></li>)}</ul>}</section>;
}
