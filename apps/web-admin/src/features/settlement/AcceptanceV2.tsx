import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Modal, Space, Typography, type ButtonProps } from "antd";
import dayjs from "dayjs";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import type { Project } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { AcceptanceFormFields, type AcceptanceFields } from "./AcceptanceFormFields";
import { settlementApi, type Acceptance } from "./api";
import { AcceptanceReview } from "./AcceptanceReview";

type Props = { batch?: Acceptance; allowed?: boolean; canSubmit?: boolean; triggerLabel?: string; triggerType?: ButtonProps["type"]; projectId: number; projectSource?: Pick<Project, "project_code" | "project_name" | "customer_name" | "pm_name" | "started_on" | "ended_on">; acceptanceSource?: Record<string, unknown>; onChanged: (batch?: Acceptance) => void; onDenied: (error: Error) => void };

export function AcceptanceV2Editor({ batch, allowed = true, canSubmit = true, triggerLabel, triggerType, projectId, projectSource, acceptanceSource, onChanged, onDenied }: Props) {
  const saveAllowed = allowed && (!batch || batch.can_edit);
  const submitAllowed = batch ? batch.can_submit : canSubmit;
  const authority = useRef({ save: saveAllowed, submit: submitAllowed });
  useLayoutEffect(() => {
    authority.current = { save: saveAllowed, submit: submitAllowed };
    return () => { authority.current = { save: false, submit: false }; };
  }, [saveAllowed, submitAllowed, projectId]);
  const [open, setOpen] = useState(false);
  const [evidenceId, setEvidenceId] = useState<number | null>(batch?.evidence_file_id ?? null);
  const [attachmentId, setAttachmentId] = useState<number | null>(batch?.acceptance_file_id ?? null);
  const [evidenceUploading, setEvidenceUploading] = useState(false);
  const [attachmentUploading, setAttachmentUploading] = useState(false);
  const uploading = evidenceUploading || attachmentUploading;
  const [missingEvidence, setMissingEvidence] = useState(false);
  const [form] = Form.useForm<AcceptanceFields>();
  const mutation = useMutation(onDenied);
  const requireSubmit = useRef(false);
  const saved = useRef(batch);
  const creationIntent = useRef<{ content: string; key: string } | null>(null);
  const save = async (submit: boolean) => {
    if (mutation.pending || uploading || !authority.current.save || (submit && !authority.current.submit)) return;
    requireSubmit.current = submit;
    let values: AcceptanceFields;
    try { values = await form.validateFields(); } catch { return; }
    if (!authority.current.save || (submit && !authority.current.submit)) return;
    if (submit && evidenceId == null) { setMissingEvidence(true); return; }
    const start = values.period?.[0]?.format("YYYY-MM-DD") || null;
    const end = values.period?.[1]?.format("YYYY-MM-DD") || null;
    if (start && end && end < start) { form.setFields([{ name: "period", errors: ["结束日期不能早于开始日期"] }]); return; }
    const fields = { amount: String(values.amount), period_start: start, period_end: end, quantity_description: values.quantity_description?.trim() || "", acceptance_url: values.acceptance_url?.trim() || "", remarks: values.remarks || "", is_final: values.acceptance_type === "FINAL", evidence_file_id: evidenceId, acceptance_file_id: attachmentId };
    const content = JSON.stringify({ ...fields, project_id: projectId });
    if (!saved.current && creationIntent.current?.content !== content) {
      creationIntent.current = { content, key: createIdempotencyKey() };
    }
    void mutation.run(async () => {
      saved.current = saved.current
        ? await settlementApi.updateAcceptance(saved.current.acceptance_id, { ...fields, version: saved.current.version })
        : await settlementApi.createAcceptance({ ...fields, project_id: projectId, workflow_version: 2, idempotency_key: creationIntent.current!.key });
      if (!submit || !saved.current.can_submit || !authority.current.submit) return saved.current;
      return settlementApi.submit(saved.current.acceptance_id, { version: saved.current.version });
    }, (result) => { setOpen(false); if (!batch) { saved.current = undefined; creationIntent.current = null; form.resetFields(); setEvidenceId(null); setAttachmentId(null); } onChanged(result); });
  };
  const openEditor = () => {
    saved.current = batch; requireSubmit.current = false; setMissingEvidence(false);
    setEvidenceId(batch?.evidence_file_id ?? null); setAttachmentId(batch?.acceptance_file_id ?? null);
    form.resetFields();
    form.setFieldsValue(batch ? {
      acceptance_type: batch.is_final ? "FINAL" : "STAGE", amount: String(batch.amount),
      period: [batch.period_start ? dayjs(batch.period_start) : null, batch.period_end ? dayjs(batch.period_end) : null],
      quantity_description: batch.quantity_description, acceptance_url: batch.acceptance_url, remarks: batch.remarks,
    } : { amount: "0" });
    setOpen(true);
  };
  if (open && !saveAllowed) setOpen(false);
  if (!saveAllowed) return null;
  return <><Button type={triggerType} onClick={openEditor}>{triggerLabel ?? (batch ? "编辑批次" : "新增验收批次")}</Button>
    <Modal title={batch ? `编辑第 ${batch.sequence} 批验收` : "发起验收"} open={open} destroyOnHidden width="min(1080px, calc(100vw - 32px))" footer={null} closable={!mutation.pending && !uploading} mask={{ closable: !mutation.pending && !uploading }} keyboard={!mutation.pending && !uploading} onCancel={() => !mutation.pending && !uploading && setOpen(false)}>
      {mutation.error && <Alert showIcon type="error" title={mutation.error.message} style={{ marginBottom: 12 }} />}
      {(projectSource || acceptanceSource) && <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[{ key: "project", label: "项目", children: `${String(acceptanceSource?.project_code ?? projectSource?.project_code ?? "") } · ${String(acceptanceSource?.project_name ?? projectSource?.project_name ?? "")}` }, { key: "customer", label: "客户", children: String(acceptanceSource?.customer_name ?? projectSource?.customer_name ?? "—") }, { key: "pm", label: "PM", children: String(acceptanceSource?.pm_name ?? projectSource?.pm_name ?? "—") }, { key: "pricing", label: "计价方式", children: String(acceptanceSource?.pricing_method || "—") }, { key: "unit-price", label: "报价单价", children: acceptanceSource?.unit_price == null ? "—" : `${String(acceptanceSource.unit_price)} ${String(acceptanceSource.currency || "CNY")}` }]} />}
      <Typography.Title level={5}>{submitAllowed ? "填写后提交" : "填写后保存草稿"}</Typography.Title>
      <Form form={form} layout="vertical" disabled={mutation.pending}>
        <AcceptanceFormFields projectId={projectId} pending={mutation.pending} requireSubmit={requireSubmit}
          evidenceId={evidenceId} attachmentId={attachmentId} evidenceName={batch?.evidence_file_name} attachmentName={batch?.acceptance_file_name}
          missingEvidence={missingEvidence} onEvidenceChange={(id) => { setEvidenceId(id); if (id != null) setMissingEvidence(false); }}
          onAttachmentChange={setAttachmentId} onEvidencePending={setEvidenceUploading} onAttachmentPending={setAttachmentUploading} />
        <Space>{submitAllowed && <Button type="primary" onClick={() => void save(true)} loading={mutation.pending} disabled={uploading}>提交验收</Button>}<Button onClick={() => void save(false)} loading={mutation.pending} disabled={uploading}>保存草稿</Button></Space>
      </Form>
    </Modal></>;
}

export function AcceptanceV2Actions({ batch, onChanged, onDenied }: { batch: Acceptance; onChanged: () => void; onDenied: (error: Error) => void }) {
  const mutation = useMutation(onDenied);
  const act = (action: "submit" | "withdraw" | "retry-billing") => void mutation.run(() => action === "submit" ? settlementApi.submit(batch.acceptance_id, { version: batch.version }) : action === "withdraw" ? settlementApi.withdraw(batch.acceptance_id, { version: batch.version }) : settlementApi.retryBilling(batch.acceptance_id, { version: batch.version }), onChanged);
  return <Space wrap>
    {batch.approval_group_id && <a href={`/acceptance-groups/${batch.approval_group_id}`}>查看合并组</a>}
    {batch.can_review && <AcceptanceReview batch={batch} onChanged={onChanged} onDenied={onDenied} />}
    {batch.can_edit && <AcceptanceV2Editor batch={batch} projectId={batch.project_id} acceptanceSource={batch.source} onChanged={onChanged} onDenied={onDenied} />}
    {batch.can_submit && <Button loading={mutation.pending} disabled={mutation.pending} onClick={() => act("submit")}>提交验收</Button>}
    {batch.can_withdraw && <Button loading={mutation.pending} disabled={mutation.pending} onClick={() => act("withdraw")}>撤回验收</Button>}
    {batch.can_retry_billing && <Button loading={mutation.pending} disabled={mutation.pending} onClick={() => act("retry-billing")}>重试财务交接</Button>}
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
  </Space>;
}
