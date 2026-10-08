import { useRef, useState } from "react";
import { Alert, Button, Checkbox, Descriptions, Form, Input, Modal, Space } from "antd";
import type { Project, Schema } from "../projects/api";
import { safeLink } from "../projects/fieldDefinitions";
import { useMutation } from "../projects/useResource";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";
import { settlementApi, type Acceptance } from "./api";
import { AcceptanceReview } from "./AcceptanceReview";

type Fields = Pick<Schema["AcceptanceCreate"], "title" | "delivery_scope" | "amount" | "material_url" | "is_final" | "period_start" | "period_end" | "quantity_description" | "acceptance_url" | "remarks">;
type Props = { batch?: Acceptance; projectId: number; projectSource?: Pick<Project, "project_code" | "project_name" | "customer_name" | "pm_name" | "started_on" | "ended_on">; acceptanceSource?: Record<string, unknown>; onChanged: () => void; onDenied: (error: Error) => void };

export function AcceptanceV2Editor({ batch, projectId, projectSource, acceptanceSource, onChanged, onDenied }: Props) {
  const [open, setOpen] = useState(false);
  const [evidenceId, setEvidenceId] = useState<number | null>(batch?.evidence_file_id ?? null);
  const [attachmentId, setAttachmentId] = useState<number | null>(batch?.acceptance_file_id ?? null);
  const [evidenceUploading, setEvidenceUploading] = useState(false);
  const [attachmentUploading, setAttachmentUploading] = useState(false);
  const uploading = evidenceUploading || attachmentUploading;
  const [missingEvidence, setMissingEvidence] = useState(false);
  const [form] = Form.useForm<Fields>();
  const mutation = useMutation(onDenied);
  const requireSubmit = useRef(false);
  const saved = useRef(batch);
  const save = async (submit: boolean) => {
    if (mutation.pending || uploading) return;
    requireSubmit.current = submit;
    let values: Fields;
    try { values = await form.validateFields(); } catch { return; }
    if (submit && evidenceId == null) { setMissingEvidence(true); return; }
    const start = values.period_start || null;
    const end = values.period_end || null;
    if (start && end && end < start) { form.setFields([{ name: "period_end", errors: ["结束日期不能早于开始日期"] }]); return; }
    const fields = { ...values, amount: String(values.amount ?? "0"), period_start: start, period_end: end, quantity_description: values.quantity_description || "", material_url: values.material_url || "", acceptance_url: values.acceptance_url || "", remarks: values.remarks || "", is_final: Boolean(values.is_final), evidence_file_id: evidenceId, acceptance_file_id: attachmentId };
    void mutation.run(async () => {
      saved.current = saved.current
        ? await settlementApi.updateAcceptance(saved.current.acceptance_id, { ...fields, version: saved.current.version })
        : await settlementApi.createAcceptance({ ...fields, project_id: projectId, workflow_version: 2 });
      if (!submit) return saved.current;
      return settlementApi.submit(saved.current.acceptance_id, { version: saved.current.version });
    }, () => { setOpen(false); if (!batch) { saved.current = undefined; form.resetFields(); setEvidenceId(null); setAttachmentId(null); } onChanged(); });
  };
  return <><Button onClick={() => { saved.current = batch; requireSubmit.current = false; setMissingEvidence(false); setEvidenceId(batch?.evidence_file_id ?? null); setAttachmentId(batch?.acceptance_file_id ?? null); form.resetFields(); form.setFieldsValue(batch ? { ...batch } : { amount: "0", is_final: false, period_start: projectSource?.started_on || undefined, period_end: projectSource?.ended_on || undefined }); setOpen(true); }}>{batch ? "编辑批次" : "新增验收批次"}</Button>
    <Modal title={batch ? `编辑第 ${batch.sequence} 批验收` : "新增验收批次"} open={open} destroyOnHidden width="min(760px, 100vw)" footer={null} onCancel={() => !mutation.pending && setOpen(false)}>
      {mutation.error && <Alert showIcon type="error" title={mutation.error.message} style={{ marginBottom: 12 }} />}
      {(projectSource || acceptanceSource) && <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[{ key: "project", label: "项目", children: `${String(acceptanceSource?.project_code ?? projectSource?.project_code ?? "") } · ${String(acceptanceSource?.project_name ?? projectSource?.project_name ?? "")}` }, { key: "customer", label: "客户", children: String(acceptanceSource?.customer_name ?? projectSource?.customer_name ?? "—") }, { key: "pm", label: "PM", children: String(acceptanceSource?.pm_name ?? projectSource?.pm_name ?? "—") }, { key: "pricing", label: "计价方式", children: String(acceptanceSource?.pricing_method || "—") }, { key: "unit-price", label: "报价单价", children: acceptanceSource?.unit_price == null ? "—" : `${String(acceptanceSource.unit_price)} ${String(acceptanceSource.currency || "CNY")}` }]} />}
      <Form form={form} layout="vertical" disabled={mutation.pending} initialValues={batch ? { ...batch } : { amount: "0", is_final: false }}>
        <Form.Item name="title" label="批次名称" rules={[{ required: true, whitespace: true }]}><Input maxLength={200} /></Form.Item>
        <Form.Item name="delivery_scope" label="交付范围" rules={[{ required: true, whitespace: true }]}><Input.TextArea rows={2} /></Form.Item>
        <Space wrap align="start">
          <Form.Item name="period_start" label="开始日期" rules={[{ validator: (_, value) => !requireSubmit.current || value ? Promise.resolve() : Promise.reject(new Error("请填写开始日期")) }]}><Input type="date" /></Form.Item>
          <Form.Item name="period_end" label="结束日期" rules={[{ validator: (_, value) => !requireSubmit.current || value ? Promise.resolve() : Promise.reject(new Error("请填写结束日期")) }]}><Input type="date" /></Form.Item>
        </Space>
        <Form.Item name="quantity_description" label="数据量描述" rules={[{ validator: (_, value: string | undefined) => !requireSubmit.current || value?.trim() ? Promise.resolve() : Promise.reject(new Error("请填写数据量描述")) }]}><Input.TextArea rows={2} maxLength={2000} /></Form.Item>
        <Form.Item name="amount" label="验收金额（CNY）" rules={[{ required: true, message: "请填写验收金额" }, { validator: (_, value) => /^(?:0|[1-9]\d{0,15})(?:\.\d{1,2})?$/.test(String(value)) ? Promise.resolve() : Promise.reject(new Error("金额须为零或正数，最多两位小数")) }]}><Input inputMode="decimal" /></Form.Item>
        <Form.Item label="验收截图" extra="提交验收前上传图片。"><ControlledFileUpload projectId={projectId} purpose="EVIDENCE" value={evidenceId} disabled={mutation.pending} onChange={(id) => { setEvidenceId(id); if (id != null) setMissingEvidence(false); }} onPendingChange={setEvidenceUploading} />{missingEvidence && evidenceId == null && <span role="alert" style={{ color: "#cf1322" }}>请上传验收截图</span>}</Form.Item>
        <Form.Item label="验收文件（选填）"><ControlledFileUpload projectId={projectId} purpose="ACCEPTANCE" value={attachmentId} disabled={mutation.pending} onChange={setAttachmentId} onPendingChange={setAttachmentUploading} /></Form.Item>
        <Form.Item name="acceptance_url" label="验收文件链接（选填）" rules={[{ validator: (_, value: string | undefined) => !value?.trim() || safeLink(value.trim()) ? Promise.resolve() : Promise.reject(new Error("请填写有效的 HTTP(S) 链接")) }]}><Input maxLength={2000} /></Form.Item>
        <Form.Item name="material_url" label="交付资料链接（选填）" rules={[{ validator: (_, value: string | undefined) => !value?.trim() || safeLink(value.trim()) ? Promise.resolve() : Promise.reject(new Error("请填写有效的 HTTP(S) 链接")) }]}><Input maxLength={2000} /></Form.Item>
        <Form.Item name="remarks" label="备注（选填）"><Input.TextArea rows={2} /></Form.Item>
        <Form.Item name="is_final" valuePropName="checked"><Checkbox>最终验收批次</Checkbox></Form.Item>
        <Space><Button onClick={() => void save(false)} loading={mutation.pending} disabled={uploading}>保存草稿</Button><Button type="primary" onClick={() => void save(true)} loading={mutation.pending} disabled={uploading}>保存并提交</Button></Space>
      </Form>
    </Modal></>;
}

export function AcceptanceV2Actions({ batch, onChanged, onDenied }: { batch: Acceptance; onChanged: () => void; onDenied: (error: Error) => void }) {
  const mutation = useMutation(onDenied);
  const act = (action: "submit" | "withdraw" | "retry-billing") => void mutation.run(() => action === "submit" ? settlementApi.submit(batch.acceptance_id, { version: batch.version }) : action === "withdraw" ? settlementApi.withdraw(batch.acceptance_id, { version: batch.version }) : settlementApi.retryBilling(batch.acceptance_id, { version: batch.version }), onChanged);
  return <Space wrap>
    {batch.can_review && <AcceptanceReview batch={batch} onChanged={onChanged} onDenied={onDenied} />}
    {batch.can_edit && <AcceptanceV2Editor batch={batch} projectId={batch.project_id} acceptanceSource={batch.source} onChanged={onChanged} onDenied={onDenied} />}
    {batch.can_submit && <Button loading={mutation.pending} disabled={mutation.pending} onClick={() => act("submit")}>提交验收</Button>}
    {batch.can_withdraw && <Button loading={mutation.pending} disabled={mutation.pending} onClick={() => act("withdraw")}>撤回验收</Button>}
    {batch.can_retry_billing && <Button loading={mutation.pending} disabled={mutation.pending} onClick={() => act("retry-billing")}>重试财务交接</Button>}
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
  </Space>;
}
