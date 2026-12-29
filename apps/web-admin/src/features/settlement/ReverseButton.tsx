import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal } from "antd";
import { useMutation } from "../projects/useResource";
import { settlementApi } from "./api";
import type { ReversalFact } from "./reversalFacts";
import "./reverseButton.css";

// Mirrors the server effects in settlement_reverse_invoice / settlement_reverse_allocation.
const REVERSAL_COPY = {
  invoice: {
    title: "确认冲销发票",
    consequence: "冲销后发票改为「已冲销」，操作不可恢复，关联应收金额及开票进度将同步退回。已有回款核销的发票，请先冲销核销。",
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
  const isInvoice = kind === "invoice";
  return <><Button danger onClick={() => { mutation.reset(); form.resetFields(); setOpen(true); }}>冲销</Button><Modal
    title={copy.title}
    open={open && allowed}
    destroyOnHidden
    confirmLoading={mutation.pending}
    closable={!mutation.pending}
    keyboard={!mutation.pending}
    mask={{ closable: !mutation.pending }}
    okText="确认冲销"
    okButtonProps={{ danger: true }}
    cancelText="取消"
    onCancel={() => { if (!mutation.pending) { mutation.reset(); setOpen(false); } }}
    onOk={() => form.submit()}
  >
    {isInvoice && <Alert
      type="error"
      showIcon
      className="reverse-invoice-risk-alert"
      title="冲销发票不可恢复，请核对以下单据信息"
      description={
        <div className="reverse-invoice-risk-body">
          <dl className="reverse-invoice-risk-facts">
            {facts.map(fact => (
              <div key={fact.label} className="reverse-invoice-risk-fact">
                <dt>{fact.label}</dt><dd>{fact.value}</dd>
              </div>
            ))}
          </dl>
          <p className="reverse-invoice-risk-consequence">{copy.consequence}</p>
        </div>
      }
    />}
    {!isInvoice && <>
      <Alert type="warning" showIcon style={{ marginBottom: 16 }} title={copy.consequence} />
      {facts.length > 0 && <Descriptions size="small" bordered column={1} style={{ marginBottom: 16 }}
        items={facts.map(fact => ({ key: fact.label, label: fact.label, children: fact.value }))} />}
    </>}
    {mutation.error && <Alert type="error" className="reverse-modal-error" title={mutation.error.message} />}
    <Form form={form} layout="vertical" onFinish={values => { if (saveAuthority.current) void mutation.run(async () => {
      if (kind === "allocation") await settlementApi.reverseAllocation(id, { version, ...values });
      else await settlementApi.reverseInvoice(id, { version, ...values });
    }, () => {
      if (kind === "allocation") window.dispatchEvent(new Event("cash-journal:changed"));
      setOpen(false);
      onChanged();
    }); }}>
      <Form.Item name="reason" label="冲销原因" rules={[{ required: true, whitespace: true, message: "请填写冲销原因" }]}>
        <Input.TextArea
          showCount
          maxLength={1000}
          placeholder={isInvoice ? "请填写冲销原因，如开票信息有误、金额调整或重复开票等" : undefined}
        />
      </Form.Item>
      <Form.Item name="evidence_url" label="冲销凭证链接" rules={[{ required: true }, { type: "url" }]}>
        <Input placeholder={isInvoice ? "请输入冲销凭证链接，如 https://..." : undefined} />
      </Form.Item>
    </Form>
  </Modal></>;
}
