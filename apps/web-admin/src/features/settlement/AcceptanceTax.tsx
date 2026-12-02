import { useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select } from "antd";
import { reasonTextAreaProps } from "@mmos/ui";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { useMutation } from "../projects/useResource";
import { settlementApi, type Acceptance } from "./api";

import { taxValues, type TaxFields } from "./validation";

export function AcceptanceTaxFields({ required = false }: { required?: boolean | (() => boolean) }) {
  const form = Form.useFormInstance();
  const basis = Form.useWatch("tax_basis", form);
  return <>
    <Form.Item name="tax_basis" label="原单是否含税" rules={[{ validator: (_, value) => value || !(typeof required === "function" ? required() : required) ? Promise.resolve() : Promise.reject(new Error("请选择原单是否含税")) }]}>
      <Select options={[{ value: "INCLUSIVE", label: "原单含税" }, { value: "EXCLUSIVE", label: "原单不含税" }]} placeholder="请选择" />
    </Form.Item>
    {basis === "INCLUSIVE" && <Form.Item name="tax_amount" label="本批实际税额" preserve={false} rules={[{ required: true, message: "请填写实际税额" }, { pattern: /^(?:0|[1-9]\d{0,15})(?:\.\d{1,2})?$/, message: "税额须为非负金额，最多两位小数" }]}>
      <Input inputMode="decimal" suffix="元" />
    </Form.Item>}
  </>;
}

export function AcceptanceTaxCorrection({ batch, onChanged, onDenied }: { batch: Acceptance; onChanged: () => void; onDenied: (error: Error) => void }) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<TaxFields & { reason: string }>();
  const request = useRef<{ content: string; key: string } | null>(null);
  const mutation = useMutation(onDenied);
  if (!batch.can_correct_tax) return null;
  const title = batch.tax_confirmed_at ? "更正验收税额" : "补录验收税额";
  return <><Button onClick={() => { form.resetFields(); form.setFieldsValue({ tax_basis: batch.tax_basis, tax_amount: batch.tax_amount }); setOpen(true); }}>{title}</Button>
    <Modal title={title} open={open} destroyOnHidden confirmLoading={mutation.pending} onCancel={() => !mutation.pending && setOpen(false)} onOk={() => form.submit()}>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" disabled={mutation.pending} onFinish={(values) => {
        if (!values.tax_basis || mutation.pending) return;
        const body = { ...taxValues(values), tax_basis: values.tax_basis, reason: values.reason.trim(), version: batch.version };
        const content = JSON.stringify([batch.acceptance_id, body]);
        if (request.current?.content !== content) request.current = { content, key: createIdempotencyKey() };
        const key = request.current.key;
        void mutation.run(() => settlementApi.correctAcceptanceTax(batch.acceptance_id, { ...body, idempotency_key: key }), () => { setOpen(false); onChanged(); });
      }}>
        <AcceptanceTaxFields required />
        <Form.Item name="reason" label="补录或更正原因" rules={[{ required: true, whitespace: true, message: "请填写原因" }]}><Input.TextArea {...reasonTextAreaProps} /></Form.Item>
      </Form>
    </Modal></>;
}
