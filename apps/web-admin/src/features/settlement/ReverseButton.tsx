import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal } from "antd";
import { useMutation } from "../projects/useResource";
import { settlementApi } from "./api";

// New invoices come only from a submitted PMO billing application; receipts only from the cash journal.
type ReverseProps = { kind: "invoice" | "receipt" | "allocation"; id: number; version: number; allowed?: boolean; onChanged: () => void; onDenied: (error: Error) => void };
export function ReverseButton({ kind, id, version, allowed = kind === "invoice", onChanged, onDenied }: ReverseProps) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<{ reason: string; evidence_url: string }>();
  const mutation = useMutation(error => { setOpen(false); onDenied(error); });
  const saveAuthority = useRef(allowed);
  useLayoutEffect(() => { saveAuthority.current = allowed; return () => { saveAuthority.current = false; }; }, [allowed]);
  if (open && !allowed) setOpen(false);
  if (!allowed || kind === "receipt") return null;
  return <><Button danger onClick={() => { mutation.reset(); form.resetFields(); setOpen(true); }}>冲销</Button><Modal title="冲销记录" open={open && allowed} destroyOnHidden confirmLoading={mutation.pending} closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }} okText="确认冲销" cancelText="取消" onCancel={() => { if (!mutation.pending) { mutation.reset(); setOpen(false); } }} onOk={() => form.submit()}>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}<Form form={form} layout="vertical" onFinish={values => { if (saveAuthority.current) void mutation.run(async () => {
        if (kind === "allocation") await settlementApi.reverseAllocation(id, { version, ...values });
        else await settlementApi.reverseInvoice(id, { version, ...values });
      }, () => {
        if (kind === "allocation") window.dispatchEvent(new Event("cash-journal:changed"));
        setOpen(false);
        onChanged();
      }); }}>
      <Form.Item name="reason" label="冲销原因" rules={[{ required: true, whitespace: true, message: "请填写冲销原因" }]}><Input.TextArea showCount maxLength={1000} /></Form.Item><Form.Item name="evidence_url" label="冲销凭证链接" rules={[{ required: true }, { type: "url" }]}><Input /></Form.Item>
    </Form></Modal></>;
}
