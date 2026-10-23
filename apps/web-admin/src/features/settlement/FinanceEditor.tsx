import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Space, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { useMutation } from "../projects/useResource";
import { settlementApi, type Receipt } from "./api";
import { ProjectSelect } from "./ProjectSelect";
import { SourceSelect } from "./SourceSelect";
import { moneyRules, moneyTotal, newRequestKey } from "./validation";
type Fields = { project_id: number; amount: string; invoice_no: string; issued_on: string; reference: string; received_on: string; evidence_url: string; allocations: { batch_id: number; receivable_id: number; amount: string; due_date: string }[] };
export function FinanceEditor({ kind, receipt, allowed = true, canAllocate = false, projectId: fixedProjectId, onChanged, onDenied }: { projectId?: number; kind: "invoice" | "receipt"; receipt?: Receipt; allowed?: boolean; canAllocate?: boolean; onChanged: () => void; onDenied: (error: Error) => void }) {
  const [open, setOpen] = useState(false); const [form] = Form.useForm<Fields>(); const [validation, setValidation] = useState("");
  const attempt = useRef<{ content: string; key: string } | null>(null);
  const mutation = useMutation((error) => { setOpen(false); onDenied(error); }); const watchedProjectId = Form.useWatch("project_id", form); const projectId = fixedProjectId ?? receipt?.project_id ?? watchedProjectId; const isReceipt = kind === "receipt";
  const canSave = allowed && (!receipt || receipt.can_allocate);
  const showAllocations = !isReceipt || (receipt ? canSave : canAllocate);
  const saveAuthority = useRef(canSave);
  const allocationAllowed = useRef(showAllocations);
  useLayoutEffect(() => { saveAuthority.current = canSave; return () => { saveAuthority.current = false; }; }, [canSave]);
  useLayoutEffect(() => { allocationAllowed.current = showAllocations; }, [showAllocations]);
  const [allocationAuthority, setAllocationAuthority] = useState(showAllocations);
  if (allocationAuthority !== showAllocations) { setAllocationAuthority(showAllocations); if (open) setOpen(false); }
  if (open && !canSave) setOpen(false);
  const title = receipt ? "分配预收款" : isReceipt ? "登记收款" : "登记发票";
  const save = (values: Fields) => {
    if (!saveAuthority.current) return;
    if (isReceipt && !allocationAllowed.current && values.allocations?.length) return;
    const allocations = values.allocations ?? [];
    if (!isReceipt && moneyTotal(allocations.map((row) => row.amount)) !== moneyTotal([values.amount])) { setValidation("发票分配合计必须等于发票金额"); return; }
    if (new Set(allocations.map((row) => isReceipt ? row.receivable_id : row.batch_id)).size !== allocations.length) { setValidation("同一来源请合并为一行"); return; }
    setValidation("");
    if (isReceipt && BigInt(moneyTotal(allocations.map((row) => row.amount)).replace(".", "")) > BigInt(moneyTotal([receipt?.unallocated_amount ?? values.amount]).replace(".", ""))) { setValidation("分配合计不能超过可用收款金额"); return; }
    const content = JSON.stringify(values); if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
    const key = attempt.current.key;
    void mutation.run<unknown>(() => receipt ? settlementApi.allocate(receipt.id, { version: receipt.version, allocations: allocations.map((row) => ({ receivable_id: row.receivable_id, amount: row.amount })) }) : isReceipt ? settlementApi.createReceipt({ project_id: fixedProjectId ?? values.project_id, amount: values.amount, received_on: values.received_on, reference: values.reference, evidence_url: values.evidence_url, idempotency_key: key, allocations: allocations.map((row) => ({ receivable_id: row.receivable_id, amount: row.amount })) }) : settlementApi.createInvoice({ project_id: fixedProjectId ?? values.project_id, amount: values.amount, issued_on: values.issued_on, invoice_no: values.invoice_no, evidence_url: values.evidence_url, idempotency_key: key, allocations: allocations.map((row) => ({ batch_id: row.batch_id, amount: row.amount, due_date: row.due_date })) }), () => { setOpen(false); attempt.current = null; onChanged(); });
  };
  if (!canSave) return null;
  return <><Button onClick={() => { form.resetFields(); form.setFieldsValue({ project_id: fixedProjectId ?? receipt?.project_id, allocations: [] }); setValidation(""); setOpen(true); }}>{title}</Button>
    <Modal width={780} title={title} open={open} destroyOnHidden confirmLoading={mutation.pending} okText="保存" cancelText="取消" onCancel={() => setOpen(false)} onOk={() => form.submit()}>
      {(mutation.error || validation) && <Alert type="error" title={validation || mutation.error?.message} />}
      <Form form={form} layout="vertical" onFinish={save}>
        {!receipt && <><Form.Item name="project_id" label="项目" rules={[{ required: true }]}>{fixedProjectId === undefined ? <ProjectSelect onChange={() => form.setFieldValue("allocations", [])} /> : <Input readOnly />}</Form.Item>
          <Space align="start" wrap><Form.Item name={isReceipt ? "reference" : "invoice_no"} label={isReceipt ? "收款流水号" : "发票号码"} rules={[{ required: true, whitespace: true }]}><Input maxLength={128} /></Form.Item>
          <Form.Item name={isReceipt ? "received_on" : "issued_on"} label={isReceipt ? "收款日期" : "开票日期"} rules={[{ required: true }]}><DateInput /></Form.Item></Space>
          <Form.Item name="amount" label={isReceipt ? "收款金额（CNY）" : "发票金额（CNY）"} rules={moneyRules}><Input inputMode="decimal" /></Form.Item>
          <Form.Item name="evidence_url" label="凭证链接" rules={[{ required: true, whitespace: true }, { type: "url" }]}><Input maxLength={2000} /></Form.Item></>}
        {receipt && <Typography.Paragraph>可分配预收款：CNY {receipt.unallocated_amount}</Typography.Paragraph>}
        <Typography.Paragraph>{isReceipt ? showAllocations ? "可暂不分配，保存为预收款；每笔核销填写本次金额。" : "保存为未分配预收款。" : "验收组请从「开票事项」登记整组发票；本入口用于原有单项目批次，请逐行填写到期日。"}</Typography.Paragraph>
        {showAllocations && <Form.List name="allocations" rules={[{ validator: async (_, rows) => { if ((!isReceipt || receipt) && !rows?.length) throw new Error("请至少添加一条分配"); } }]}>{(fields, { add, remove }, { errors }) => <>
          {fields.map((field) => <div key={field.key} style={{ border: "1px solid var(--mmos-border)", borderRadius: "var(--mmos-radius-control)", padding: 12, marginBottom: 12 }}>
            <Form.Item name={[field.name, isReceipt ? "receivable_id" : "batch_id"]} label={isReceipt ? "应收款" : "验收批次"} rules={[{ required: true }]}>{projectId ? <SourceSelect onDenied={onDenied} key={projectId} projectId={projectId} receipt={isReceipt} /> : <Input disabled placeholder="先选择项目" />}</Form.Item>
            <Space align="start" wrap><Form.Item name={[field.name, "amount"]} label="本次分配金额（CNY）" rules={moneyRules}><Input inputMode="decimal" /></Form.Item>
            {!isReceipt && <Form.Item name={[field.name, "due_date"]} label="到期日" rules={[{ required: true }]}><DateInput /></Form.Item>}<Button onClick={() => remove(field.name)}>移除</Button></Space>
          </div>)}<Form.ErrorList errors={errors} /><Button disabled={!projectId || fields.length >= 100} onClick={() => add()}>添加分配</Button>
        </>}</Form.List>}
      </Form>
    </Modal></>;
}
export function ReverseButton({ kind, id, version, allowed = true, onChanged, onDenied }: { kind: "invoice" | "receipt" | "allocation"; id: number; version: number; allowed?: boolean; onChanged: () => void; onDenied: (error: Error) => void }) {
  const [open, setOpen] = useState(false); const [form] = Form.useForm<{ reason: string; evidence_url: string }>(); const mutation = useMutation((error) => { setOpen(false); onDenied(error); });
  const saveAuthority = useRef(allowed);
  useLayoutEffect(() => { saveAuthority.current = allowed; return () => { saveAuthority.current = false; }; }, [allowed]);
  if (open && !allowed) setOpen(false);
  if (!allowed) return null;
  return <><Button danger onClick={() => { form.resetFields(); setOpen(true); }}>冲销</Button><Modal title="冲销记录" open={open} destroyOnHidden confirmLoading={mutation.pending} okText="确认冲销" cancelText="取消" onCancel={() => setOpen(false)} onOk={() => form.submit()}>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}<Form form={form} layout="vertical" onFinish={(values) => { if (saveAuthority.current) void mutation.run<unknown>(() => (kind === "invoice" ? settlementApi.reverseInvoice : kind === "receipt" ? settlementApi.reverseReceipt : settlementApi.reverseAllocation)(id, { version, ...values }), () => { setOpen(false); onChanged(); }); }}>
      <Form.Item name="reason" label="冲销原因" rules={[{ required: true, whitespace: true, message: "请填写冲销原因" }]}><Input.TextArea showCount maxLength={1000} /></Form.Item>
      <Form.Item name="evidence_url" label="冲销凭证链接" rules={[{ required: true }, { type: "url" }]}><Input /></Form.Item>
    </Form></Modal></>;
}
