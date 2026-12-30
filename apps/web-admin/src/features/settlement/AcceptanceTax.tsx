import { useRef, useState } from "react";
import { Alert, Button, Col, Form, Input, Modal, Row, Select } from "antd";
import { reasonTextAreaProps } from "@mmos/ui";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { useMutation } from "../projects/useResource";
import { settlementApi, type Acceptance } from "./api";

import { calculateInclusiveTax, initialTaxFields, parseMoneyCents, syncTaxFormOnChange, taxValues, type TaxFields } from "./validation";

export function AcceptanceTaxFields({
  required = false,
  amount,
  layout = "stack",
  compact = false,
}: {
  required?: boolean | (() => boolean);
  amount?: string | number | null;
  layout?: "stack" | "row";
  compact?: boolean;
}) {
  const basisItem = (
    <Form.Item
      name="tax_basis"
      label="原单是否含税"
      rules={[{ validator: (_, value) => value || !(typeof required === "function" ? required() : required) ? Promise.resolve() : Promise.reject(new Error("请选择原单是否含税")) }]}
    >
      <Select options={[{ value: "INCLUSIVE", label: "原单含税" }, { value: "EXCLUSIVE", label: "原单不含税" }]} placeholder="请选择" />
    </Form.Item>
  );

  const taxArea = (
    <Form.Item
      noStyle
      shouldUpdate={(prev, next) =>
        prev.tax_basis !== next.tax_basis ||
        prev.amount !== next.amount ||
        prev.tax_amount !== next.tax_amount
      }
    >
      {(form) => {
        const basis = form.getFieldValue("tax_basis") as TaxFields["tax_basis"] | undefined;
        if (basis !== "INCLUSIVE" && basis !== "EXCLUSIVE") return null;
        const effectiveAmount = amount !== undefined ? amount : form.getFieldValue("amount");
        const watchedTaxAmount = form.getFieldValue("tax_amount") as string | number | null | undefined;
        const calculatedTax = calculateInclusiveTax(effectiveAmount);
        const calculatedCents = parseMoneyCents(calculatedTax);
        const currentTaxCents = parseMoneyCents(watchedTaxAmount);
        const differsFromCalculated = basis === "INCLUSIVE" && calculatedTax != null && currentTaxCents !== calculatedCents;

        const taxExtra = basis === "INCLUSIVE" ? (
          <div>
            <div>计算口径：验收金额 ÷ 1.06 × 0.06（四舍五入保留两位小数），支持手动修改</div>
            {calculatedTax != null && (
              <div>
                当前口径测算：{calculatedTax} 元
                {differsFromCalculated && (
                  <Button
                    type="link"
                    size="small"
                    style={{ paddingInline: 4, height: "auto" }}
                    onClick={() => form.setFields([{ name: "tax_amount", value: calculatedTax, errors: [] }])}
                  >
                    按口径重算
                  </Button>
                )}
              </div>
            )}
          </div>
        ) : "不含税时不自动计算税额，可留空或手动填写非负实际税额（不超过原单验收金额）；经营汇总的不含税金额仍按验收金额计入。";

        const taxItem = (
          <Form.Item
            name="tax_amount"
            label="本批实际税额"
            dependencies={["tax_basis", "amount"]}
            preserve={false}
            required={basis === "INCLUSIVE"}
            extra={compact ? undefined : taxExtra}
            rules={[
              {
                validator: (_, value) => {
                  const currentBasis = form.getFieldValue("tax_basis") as TaxFields["tax_basis"] | undefined;
                  const raw = value == null ? "" : String(value).trim();
                  if (!raw) {
                    return currentBasis === "INCLUSIVE"
                      ? Promise.reject(new Error("请填写实际税额"))
                      : Promise.resolve();
                  }
                  const taxCents = parseMoneyCents(raw);
                  if (taxCents == null) {
                    return Promise.reject(new Error("税额须为非负金额，不支持前导零，最多 12 位整数和 2 位小数"));
                  }
                  const currentAmount = amount !== undefined ? amount : form.getFieldValue("amount");
                  const amountCents = parseMoneyCents(currentAmount);
                  if (currentBasis === "INCLUSIVE" && amountCents != null) {
                    if (amountCents === 0n && taxCents !== 0n) {
                      return Promise.reject(new Error("零元含税验收的实际税额须为 0"));
                    }
                    if (amountCents > 0n && taxCents >= amountCents) {
                      return Promise.reject(new Error("本批实际税额须大于等于零且小于原单金额"));
                    }
                  }
                  if (currentBasis === "EXCLUSIVE" && amountCents != null && taxCents > amountCents) {
                    return Promise.reject(new Error("本批实际税额不能超过原单验收金额"));
                  }
                  return Promise.resolve();
                },
              },
            ]}
          >
            <Input
              inputMode="decimal"
              suffix="元"
              placeholder={basis === "INCLUSIVE" ? "自动按口径计算，支持手动修改" : "选填，可留空或手动填写"}
            />
          </Form.Item>
        );

        return layout === "row" ? <Col xs={24} md={12}>{taxItem}</Col> : taxItem;
      }}
    </Form.Item>
  );

  if (layout === "row") {
    return (
      <Row gutter={[16, 0]}>
        <Col xs={24} md={12}>{basisItem}</Col>
        {taxArea}
      </Row>
    );
  }

  return <>
    {basisItem}
    {taxArea}
  </>;
}

export function AcceptanceTaxCorrection({ batch, onChanged, onDenied }: { batch: Acceptance; onChanged: () => void; onDenied: (error: Error) => void }) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<TaxFields & { reason: string }>();
  const request = useRef<{ content: string; key: string } | null>(null);
  const mutation = useMutation(onDenied);
  if (!batch.can_correct_tax) return null;
  const title = batch.tax_confirmed_at ? "更正验收税额" : "补录验收税额";
  const initialValues = initialTaxFields(batch);
  return <><Button onClick={() => { mutation.reset(); form.resetFields(); form.setFieldsValue(initialValues); setOpen(true); }}>{title}</Button>
    <Modal title={title} open={open} destroyOnHidden confirmLoading={mutation.pending} onCancel={() => { if (!mutation.pending) { mutation.reset(); setOpen(false); } }} onOk={() => form.submit()}>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Form
        form={form}
        layout="vertical"
        initialValues={initialValues}
        disabled={mutation.pending}
        onValuesChange={(changed, all) => syncTaxFormOnChange(form, changed, all, batch.amount)}
        onFinish={(values) => {
          if (!values.tax_basis || mutation.pending) return;
          const body = { ...taxValues(values), tax_basis: values.tax_basis, reason: values.reason.trim(), version: batch.version };
          const content = JSON.stringify([batch.acceptance_id, body]);
          if (request.current?.content !== content) request.current = { content, key: createIdempotencyKey() };
          const key = request.current.key;
          void mutation.run(() => settlementApi.correctAcceptanceTax(batch.acceptance_id, { ...body, idempotency_key: key }), () => { setOpen(false); onChanged(); });
        }}
      >
        <AcceptanceTaxFields required amount={batch.amount} />
        <Form.Item name="reason" label="补录或更正原因" rules={[{ required: true, whitespace: true, message: "请填写原因" }]}><Input.TextArea {...reasonTextAreaProps} /></Form.Item>
      </Form>
    </Modal></>;
}
