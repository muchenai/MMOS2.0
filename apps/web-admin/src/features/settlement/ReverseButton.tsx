import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal } from "antd";
import { useMutation } from "../projects/useResource";
import { settlementApi } from "./api";
import type { ReversalFact } from "./reversalFacts";

// Mirrors the server effects in settlement_reverse_invoice / settlement_reverse_allocation.
const REVERSAL_COPY = {
  invoice: {
    title: "冲销发票",
    consequence: "冲销后这张发票改为「已冲销」，开票进度按冲销后的结果重新计算。冲销不能撤销；已有回款核销的发票，需要先冲销核销。",
  },
  allocation: {
    title: "冲销回款核销",
    consequence: "本次核销的回款恢复为未分配，对应发票的未收金额相应增加，日记账里的这笔业务关联同步解除。冲销不能撤销。",
  },
  internalTransfer: {
    title: "冲销回款核销",
    consequence: "仅释放本次核销金额，对应发票的未收金额相应增加。原银行收入和转预收关系保留。冲销不能撤销。",
  },
} as const;

type ReverseProps = { kind: "invoice" | "receipt" | "allocation"; internalTransfer?: boolean; id: number; version: number; allowed?: boolean; facts?: ReversalFact[]; onChanged: () => void; onDenied: (error: Error) => void };
export function ReverseButton({ kind, internalTransfer, id, version, allowed = kind === "invoice", facts = [], onChanged, onDenied }: ReverseProps) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<{ reason: string; evidence_url: string }>();
  const mutation = useMutation(error => { setOpen(false); onDenied(error); });
  const saveAuthority = useRef(allowed);
  useLayoutEffect(() => { saveAuthority.current = allowed; return () => { saveAuthority.current = false; }; }, [allowed]);
  if (open && !allowed) setOpen(false);
  if (!allowed || kind === "receipt") return null;
  const copy = REVERSAL_COPY[kind === "allocation" && internalTransfer ? "internalTransfer" : kind];
  return <><Button danger onClick={() => { mutation.reset(); form.resetFields(); setOpen(true); }}>冲销</Button><Modal title={copy.title} open={open && allowed} destroyOnHidden confirmLoading={mutation.pending} closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }} okText="确认冲销" okButtonProps={{ danger: true }} cancelText="取消" onCancel={() => { if (!mutation.pending) { mutation.reset(); setOpen(false); } }} onOk={() => form.submit()}>
    <Alert type="warning" showIcon style={{ marginBottom: 16 }} title={copy.consequence} />
    {facts.length > 0 && <Descriptions size="small" bordered column={1} style={{ marginBottom: 16 }} items={facts.map((fact, index) => ({ key: String(index), label: fact.label, children: fact.value }))} />}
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
