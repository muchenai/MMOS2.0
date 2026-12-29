import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal } from "antd";
import { canReadField, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { useMutation } from "../projects/useResource";
import { settlementApi } from "./api";
import "./reverseButton.css";

export type InvoiceReversalTarget = {
  invoice_no?: string | null;
  amount?: string | null;
  project_name?: string | null;
  field_access?: FieldAccessMap | null;
};

function formatInvoiceField(
  access: FieldAccessMap | null | undefined,
  key: "invoice_no" | "amount" | "project_name",
  value: string | null | undefined,
): string {
  if (access && !canReadField(access, key)) return "无权限";
  const text = typeof value === "string" ? value.trim() : "";
  return text || "-";
}

// New invoices come only from a submitted PMO billing application; receipts only from the cash journal.
type ReverseProps = {
  kind: "invoice" | "receipt" | "allocation";
  id: number;
  version: number;
  allowed?: boolean;
  invoice?: InvoiceReversalTarget;
  onChanged: () => void;
  onDenied: (error: Error) => void;
};

export function ReverseButton({ kind, id, version, allowed = kind === "invoice", invoice, onChanged, onDenied }: ReverseProps) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<{ reason: string; evidence_url: string }>();
  const mutation = useMutation(error => { setOpen(false); onDenied(error); });
  const saveAuthority = useRef(allowed);
  useLayoutEffect(() => { saveAuthority.current = allowed; return () => { saveAuthority.current = false; }; }, [allowed]);
  if (open && !allowed) setOpen(false);
  if (!allowed || kind === "receipt") return null;

  const isInvoice = kind === "invoice";
  const invoiceNo = formatInvoiceField(invoice?.field_access, "invoice_no", invoice?.invoice_no);
  const invoiceAmount = formatInvoiceField(invoice?.field_access, "amount", invoice?.amount);
  const invoiceProject = formatInvoiceField(invoice?.field_access, "project_name", invoice?.project_name);

  return <><Button danger onClick={() => { mutation.reset(); form.resetFields(); setOpen(true); }}>冲销</Button><Modal
    title={isInvoice ? "确认冲销发票" : "冲销记录"}
    open={open && allowed}
    destroyOnHidden
    confirmLoading={mutation.pending}
    closable={!mutation.pending}
    keyboard={!mutation.pending}
    mask={{ closable: !mutation.pending }}
    okText="确认冲销"
    okButtonProps={isInvoice ? { danger: true } : undefined}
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
            <div className="reverse-invoice-risk-fact"><dt>发票号：</dt><dd>{invoiceNo}</dd></div>
            <div className="reverse-invoice-risk-fact"><dt>金额（元）：</dt><dd>{invoiceAmount}</dd></div>
            <div className="reverse-invoice-risk-fact"><dt>关联项目：</dt><dd>{invoiceProject}</dd></div>
          </dl>
          <p className="reverse-invoice-risk-consequence">
            冲销后当前发票状态将变更为「已冲销」且操作不可恢复，关联应收金额及开票进度将同步退回。
          </p>
        </div>
      }
    />}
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
