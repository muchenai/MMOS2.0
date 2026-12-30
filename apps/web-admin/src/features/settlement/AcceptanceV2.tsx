import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { Alert, Button, Descriptions, Form, Modal, Space, Typography, type ButtonProps } from "antd";
import dayjs from "dayjs";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { spaLinkProps } from "../../shared/navigation/spaLink";
import { formatUnitPrice } from "../../shared/presentation/formatUnitPrice";
import type { Project } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { initialTaxFields, syncTaxFormOnChange, taxValues } from "./validation";
import { AcceptanceFormFields, type AcceptanceFields } from "./AcceptanceFormFields";
import { settlementApi, type Acceptance } from "./api";

function latestDraft(batch: Acceptance, saved?: Acceptance) {
  return saved?.acceptance_id === batch.acceptance_id && saved.version > batch.version ? saved : batch;
}

type Props = { autoOpen?: boolean; onCancel?: () => void; canViewSummary?: boolean; batch?: Acceptance; allowed?: boolean; canSubmit?: boolean; triggerLabel?: string; triggerType?: ButtonProps["type"]; triggerStyle?: CSSProperties; projectId: number; projectSource?: Pick<Project, "project_code" | "project_name" | "customer_name" | "pm_name" | "started_on" | "ended_on">; acceptanceSource?: Record<string, unknown>; onChanged: (batch?: Acceptance) => void; onDraftSaved?: (batch: Acceptance) => void; onDenied: (error: Error) => void };

export function AcceptanceV2Editor({ autoOpen = false, onCancel, canViewSummary = false, batch, allowed = true, canSubmit = true, triggerLabel, triggerType, triggerStyle, projectId, projectSource, acceptanceSource, onChanged, onDraftSaved = onChanged, onDenied }: Props) {
  const saveAllowed = allowed && (!batch || batch.can_edit);
  const submitAllowed = canSubmit && (!batch || batch.can_submit);
  const authority = useRef({ save: saveAllowed, submit: submitAllowed });
  useLayoutEffect(() => {
    authority.current = { save: saveAllowed, submit: submitAllowed };
    return () => { authority.current = { save: false, submit: false }; };
  }, [saveAllowed, submitAllowed, projectId]);
  const [open, setOpen] = useState(autoOpen);
  const [loadedSource, setLoadedSource] = useState<{ projectId: number; source?: Record<string, unknown> }>();
  const [contextError, setContextError] = useState<Error>();
  useEffect(() => {
    if (!open || !canViewSummary || acceptanceSource || batch) return;
    const controller = new AbortController();
    settlementApi.summary(projectId, controller.signal).then(summary => {
      if (!controller.signal.aborted) setLoadedSource({ projectId, source: summary.acceptance_source });
    }).catch((error: Error) => { if (!controller.signal.aborted) setContextError(error); });
    return () => controller.abort();
  }, [open, canViewSummary, projectId, acceptanceSource, batch]);
  const contextSource = acceptanceSource ?? (canViewSummary && loadedSource?.projectId === projectId ? loadedSource.source : undefined);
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
  const savedContent = useRef<string | undefined>(undefined);
  const [submitting, setSubmitting] = useState(false);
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
    const fields = { ...taxValues(values), amount: String(values.amount).trim(), period_start: start, period_end: end, quantity_description: values.quantity_description?.trim() || "", acceptance_url: values.acceptance_url?.trim() || "", remarks: values.remarks || "", is_final: values.acceptance_type === "FINAL", evidence_file_id: evidenceId, acceptance_file_id: attachmentId };
    const content = JSON.stringify({ ...fields, project_id: projectId });
    if (!saved.current && creationIntent.current?.content !== content) {
      creationIntent.current = { content, key: createIdempotencyKey() };
    }
    void mutation.run(async () => {
      if (!submit || !saved.current || savedContent.current !== content) {
        setSubmitting(false);
        saved.current = saved.current
          ? await settlementApi.updateAcceptance(saved.current.acceptance_id, { ...fields, version: saved.current.version })
          : await settlementApi.createAcceptance({ ...fields, project_id: projectId, workflow_version: 2, idempotency_key: creationIntent.current!.key });
        if (!submit || !saved.current.can_submit || !authority.current.submit) return saved.current;
        savedContent.current = content;
        if (batch) onDraftSaved(saved.current);
      }
      setSubmitting(true);
      return settlementApi.submit(saved.current.acceptance_id, { version: saved.current.version });
    }, (result) => { setOpen(false); if (!batch) { saved.current = undefined; creationIntent.current = null; form.resetFields(); setEvidenceId(null); setAttachmentId(null); } onChanged(result); });
  };
  const editorValues = (target?: Acceptance): AcceptanceFields => target ? {
    ...initialTaxFields(target), acceptance_type: target.is_final ? "FINAL" : "STAGE", amount: String(target.amount),
    period: [target.period_start ? dayjs(target.period_start) : null, target.period_end ? dayjs(target.period_end) : null],
    quantity_description: target.quantity_description, acceptance_url: target.acceptance_url, remarks: target.remarks,
  } : { amount: "0", ...initialTaxFields(undefined, "0") };
  const openEditor = () => {
    mutation.reset();
    const target = batch && latestDraft(batch, saved.current);
    saved.current = target;
    savedContent.current = undefined;
    requireSubmit.current = false;
    setMissingEvidence(false);
    setEvidenceId(target?.evidence_file_id ?? null);
    setAttachmentId(target?.acceptance_file_id ?? null);
    form.resetFields();
    form.setFieldsValue(editorValues(target));
    setOpen(true);
  };
  const cancel = () => {
    if (mutation.pending || uploading) return;
    mutation.reset();
    setOpen(false);
    if (!batch && saved.current) {
      creationIntent.current = null;
      onChanged(saved.current);
      saved.current = undefined;
    } else onCancel?.();
  };
  if (open && !saveAllowed) setOpen(false);
  if (!saveAllowed) return null;
  return <>{!autoOpen && <Button size={batch ? "small" : undefined} type={triggerType} style={triggerStyle} onClick={openEditor}>{triggerLabel ?? (batch ? "编辑批次" : "新增验收批次")}</Button>}
    <Modal title={batch ? `编辑第 ${batch.sequence} 批验收` : "发起验收"} open={open} destroyOnHidden width="min(1080px, calc(100vw - 32px))" footer={null} closable={!mutation.pending && !uploading} mask={{ closable: !mutation.pending && !uploading }} keyboard={!mutation.pending && !uploading} onCancel={cancel}>
      {mutation.error && <Alert showIcon type="error" title={submitting ? "草稿已保存，提交失败" : mutation.error.message}
        description={submitting ? mutation.error.message : undefined} style={{ marginBottom: 12 }} />}
      {contextError && <Alert type="warning" showIcon title="项目计价信息加载失败" description={contextError.message} />}
      {(projectSource || contextSource) && <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[{ key: "project", label: "项目", children: `${String(contextSource?.project_code ?? projectSource?.project_code ?? "") } · ${String(contextSource?.project_name ?? projectSource?.project_name ?? "")}` }, { key: "customer", label: "客户", children: String(contextSource?.customer_name ?? projectSource?.customer_name ?? "—") }, { key: "pm", label: "PM", children: String(contextSource?.pm_name ?? projectSource?.pm_name ?? "—") }, { key: "pricing", label: "计价方式", children: String(contextSource?.pricing_method || "暂无可用计价信息") }, { key: "unit-price", label: "报价单价", children: contextSource?.unit_price == null || String(contextSource.unit_price).trim() === "" ? "暂无可用报价单价" : `${formatUnitPrice(contextSource.unit_price as string | number)} ${String(contextSource.currency || "CNY")}` }]} />}
      <Typography.Title level={5}>{submitAllowed ? "填写后提交" : "填写后保存草稿"}</Typography.Title>
      <Form form={form} layout="vertical" initialValues={editorValues(batch)} onValuesChange={(changed, all) => syncTaxFormOnChange(form, changed, all)} disabled={mutation.pending}>
        <AcceptanceFormFields projectId={projectId} pending={mutation.pending} requireSubmit={requireSubmit}
          evidenceId={evidenceId} attachmentId={attachmentId} evidenceName={batch?.evidence_file_name} attachmentName={batch?.acceptance_file_name}
          missingEvidence={missingEvidence} onEvidenceChange={(id) => { setEvidenceId(id); if (id != null) setMissingEvidence(false); }}
          onAttachmentChange={setAttachmentId} onEvidencePending={setEvidenceUploading} onAttachmentPending={setAttachmentUploading} />
        <Space>{submitAllowed && <Button type="primary" onClick={() => void save(true)} loading={mutation.pending} disabled={uploading}>提交验收</Button>}<Button onClick={() => void save(false)} loading={mutation.pending} disabled={uploading}>保存草稿</Button></Space>
      </Form>
    </Modal></>;
}

export function AcceptanceV2Actions({ batch, navigate, onChanged, onDenied, variant = "button" }: { batch: Acceptance; navigate?: (path: string) => void; onChanged: () => void; onDenied: (error: Error) => void; variant?: "button" | "link" }) {
  const mutation = useMutation(onDenied);
  // Reloading the list unmounts the editor. Apply the saved version immediately and reload on close.
  const [draft, setDraft] = useState<Acceptance>();
  const current = latestDraft(batch, draft);
  const act = (action: "submit" | "withdraw" | "retry-billing") => void mutation.run(() => action === "submit" ? settlementApi.submit(current.acceptance_id, { version: current.version }) : action === "withdraw" ? settlementApi.withdraw(current.acceptance_id, { version: current.version }) : settlementApi.retryBilling(current.acceptance_id, { version: current.version }), onChanged);
  const isLink = variant === "link";
  const actionType = isLink ? "link" : undefined;
  const actionStyle = isLink ? { paddingInline: 0 } : undefined;
  return <Space wrap size={isLink ? [12, 4] : [8, 4]}>
    {batch.approval_group_id && <a {...spaLinkProps(`/acceptance-groups/${batch.approval_group_id}`, navigate)}>查看合并组</a>}
    {batch.can_review && batch.review_todo_id && <Button type="link" size="small" style={{ paddingInline: 0 }} onClick={() => { const path = `/todos/${batch.review_todo_id}`; if (navigate) navigate(path); else window.location.assign(path); }}>审核验收</Button>}
    {batch.can_edit && <AcceptanceV2Editor batch={current} canSubmit={batch.can_submit} triggerType={actionType} triggerStyle={actionStyle} projectId={batch.project_id} acceptanceSource={current.source}
      onDraftSaved={setDraft} onCancel={() => { if (current === draft) onChanged(); }} onChanged={onChanged} onDenied={onDenied} />}
    {batch.can_submit && <Button type={actionType} size="small" style={actionStyle} loading={mutation.pending} disabled={mutation.pending} onClick={() => act("submit")}>提交验收</Button>}
    {batch.can_withdraw && <Button type={actionType} size="small" style={actionStyle} loading={mutation.pending} disabled={mutation.pending} onClick={() => act("withdraw")}>撤回验收</Button>}
    {batch.can_retry_billing && <Button type={actionType} size="small" style={actionStyle} loading={mutation.pending} disabled={mutation.pending} onClick={() => act("retry-billing")}>重试财务交接</Button>}
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
  </Space>;
}
