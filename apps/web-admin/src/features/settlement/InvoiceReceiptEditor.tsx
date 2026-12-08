import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { BankAccountField } from "../banking/BankAccountField";
import { useMutation } from "../projects/useResource";
import { allocationTotal, cashCents, cashInputCents, cashMoney } from "../operations/cashMoney";
import { newRequestKey } from "./validation";
import { settlementApi, type Invoice } from "./api";

type Values = { bank_account_id?: number; cumulative_amount: string; received_on: string; payer: string; summary: string; allocations: { amount: string }[] };
const amountRules = [
  { required: true, message: "请填写累计金额，无回款填0" },
  {
    validator: (_: unknown, value: string) => {
      const text = value == null ? "" : String(value).trim();
      if (!text) return Promise.resolve();
      return cashInputCents(text) !== null
        ? Promise.resolve()
        : Promise.reject(new Error("请输入非负金额，不支持前导零，最多 12 位整数和 2 位小数"));
    },
  },
];

export function InvoiceReceiptEditor({ invoice, allowed, onChanged, onDenied }: { invoice: Invoice; allowed: boolean; onChanged: () => void; onDenied?: (error: Error) => void }) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<Values>();
  const [validation, setValidation] = useState("");
  const authority = useRef(allowed);
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const mutation = useMutation(onDenied);
  const cumulative = Form.useWatch("cumulative_amount", form) as string | undefined;
  const amount = cashInputCents(cumulative);
  const previous = cashCents(invoice.received_amount);
  const delta = amount === null || previous === null || amount < previous ? null : amount - previous;
  useLayoutEffect(() => { authority.current = allowed; return () => { authority.current = false; }; }, [allowed]);
  if (open && !allowed) setOpen(false);
  if (!allowed) return null;
  return <><Button type="primary" onClick={() => {
    attempt.current = undefined;
    mutation.reset();
    setValidation("");
    form.resetFields();
    form.setFieldsValue({ cumulative_amount: invoice.received_amount ?? "", payer: "", summary: `发票 ${invoice.invoice_no} 回款`, allocations: invoice.allocations.map(line => ({ amount: line.received_amount ?? "" })) });
    setOpen(true);
  }}>登记回款</Button>
    <Modal title={`登记回款 · ${invoice.invoice_no}`} open={open && allowed} width={800} destroyOnHidden okText="保存回款" cancelText="取消" confirmLoading={mutation.pending} onCancel={() => { if (!mutation.pending) { mutation.reset(); setOpen(false); } }} onOk={() => form.submit()}>

      {(mutation.error || validation) && <Alert type="error" showIcon title={validation || mutation.error?.message} />}
      <Form form={form} layout="vertical" onFinish={values => {
        if (!authority.current) return;
        setValidation("");
        const current = cashCents(invoice.received_amount);
        const next = cashInputCents(values.cumulative_amount);
        const maximum = cashCents(invoice.amount);
        if (current === null || next === null || maximum === null) { setValidation("原回款金额尚未核实，请刷新后重试"); return; }
        if (next < current) { setValidation("本期仅支持累计回款增加；调减更正待后续功能开放"); return; }
        if (next > maximum) { setValidation("累计回款不能超过整票应收金额"); return; }
        const links: { receivable_id: number; amount: string }[] = [];
        for (const [index, line] of invoice.allocations.entries()) {
          const selected = cashInputCents(values.allocations?.[index]?.amount);
          const old = cashCents(line.received_amount);
          const ceiling = cashCents(line.amount);
          if (!line.receivable_id || selected === null || old === null || ceiling === null || selected < old || selected > ceiling) { setValidation("各验收累计回款须有效、不低于原金额且不超过本验收应收"); return; }
          if (selected > 0n) links.push({ receivable_id: line.receivable_id, amount: cashMoney(selected) });
        }
        const sum = allocationTotal(links.map(line => line.amount));
        if ((sum ?? 0n) !== next) { setValidation("各验收累计分配合计必须等于整票累计回款"); return; }
        const body = { ...(values.bank_account_id ? { bank_account_id: values.bank_account_id } : {}), version: invoice.version, cumulative_amount: cashMoney(next), received_on: values.received_on, payer: values.payer.trim(), summary: values.summary.trim(), allocations: links };
        const content = JSON.stringify(body);
        if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
        void mutation.run(() => settlementApi.registerInvoiceReceipt(invoice.id, { ...body, idempotency_key: attempt.current!.key }), () => {
          setOpen(false);
          window.dispatchEvent(new Event("cash-journal:changed"));
          onChanged();
        });
      }}>
        <Form.Item name="cumulative_amount" label="整票累计回款（元）" validateFirst rules={amountRules}><Input inputMode="decimal" disabled={mutation.pending} /></Form.Item>
        <Typography.Paragraph role="status">当前已收 {invoice.received_amount ?? "—"} 元；本次新增收入 {delta === null ? "—" : `${cashMoney(delta)} 元`}</Typography.Paragraph>
        <BankAccountField disabled={mutation.pending} />
        <Form.Item name="received_on" label="实际回款日期" rules={[{ required: true, message: "请选择实际回款日期" }]}><DateInput disabled={mutation.pending} /></Form.Item>
        <Form.Item name="payer" label="付款人" rules={[{ required: true, whitespace: true, message: "请填写付款人" }]}><Input maxLength={200} disabled={mutation.pending} /></Form.Item>
        <Form.Item name="summary" label="回款摘要" rules={[{ required: true, whitespace: true, message: "请填写回款摘要" }]}><Input maxLength={1000} disabled={mutation.pending} /></Form.Item>
        <Typography.Title level={5}>各验收累计分配</Typography.Title>

        {invoice.allocations.map((line, index) => <Form.Item key={line.id} name={["allocations", index, "amount"]} label={`${line.project_name} · ${line.acceptance_no || line.batch_title}`} extra={`应收 ${line.amount} 元，原累计回款 ${line.received_amount ?? "—"} 元`} validateFirst rules={amountRules}><Input inputMode="decimal" disabled={mutation.pending} /></Form.Item>)}
      </Form>
    </Modal>
  </>;
}
