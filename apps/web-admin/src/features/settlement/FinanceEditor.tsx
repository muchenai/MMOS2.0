import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal } from "antd";
import { useMutation } from "../projects/useResource";
import { settlementApi, type Receipt } from "./api";
type EditorProps = { projectId?: number; kind: "invoice" | "receipt"; receipt?: Receipt; allowed?: boolean; canAllocate?: boolean; onChanged: () => void; onDenied: (error: Error) => void };
/** New invoices are created only from a submitted PMO billing application. */
export function FinanceEditor(_props: EditorProps) { void _props; return null; }

type ReverseProps = { kind: "invoice" | "receipt" | "allocation"; id: number; version: number; allowed?: boolean; onChanged: () => void; onDenied: (error: Error) => void };
export function ReverseButton(props: ReverseProps) { return props.kind === "invoice" ? <InvoiceReverseButton {...props} /> : null; }
function InvoiceReverseButton({ id, version, allowed = true, onChanged, onDenied }: ReverseProps) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<{ reason: string; evidence_url: string }>();
  const mutation = useMutation(error => { setOpen(false); onDenied(error); });
  const saveAuthority = useRef(allowed);
  useLayoutEffect(() => { saveAuthority.current = allowed; return () => { saveAuthority.current = false; }; }, [allowed]);
  if (open && !allowed) setOpen(false);
  if (!allowed) return null;
  return <><Button danger onClick={() => { form.resetFields(); setOpen(true); }}>冲销</Button><Modal title="冲销记录" open={open && allowed} destroyOnHidden confirmLoading={mutation.pending} okText="确认冲销" cancelText="取消" onCancel={() => setOpen(false)} onOk={() => form.submit()}>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}<Form form={form} layout="vertical" onFinish={values => { if (saveAuthority.current) void mutation.run(() => settlementApi.reverseInvoice(id, { version, ...values }), () => { setOpen(false); onChanged(); }); }}>
      <Form.Item name="reason" label="冲销原因" rules={[{ required: true, whitespace: true, message: "请填写冲销原因" }]}><Input.TextArea showCount maxLength={1000} /></Form.Item><Form.Item name="evidence_url" label="冲销凭证链接" rules={[{ required: true }, { type: "url" }]}><Input /></Form.Item>
    </Form></Modal></>;
}
