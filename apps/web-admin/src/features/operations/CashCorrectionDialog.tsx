import { useRef } from "react";
import { Alert, Button, Form, Input, Modal, Select, Space, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { BankAccountField } from "../banking/BankAccountField";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { useMutation } from "../projects/useResource";
import { moneyRules } from "../settlement/validation";
import { CashBusinessAllocations } from "./CashBusinessAllocations";
import { cashAllocationInputs, type CashAllocationValues } from "./cashAllocationInputs";
import { cashCents } from "./cashMoney";
import { cashAdjustmentsApi } from "./cashAdjustmentsApi";
import { cashPurposes, type CashPurpose } from "./cashPurposes";
import type { CashActionDialogProps } from "./CashEntryActions";

type Values = { bank_account_id?: number; mode: "VOID" | "REPLACE"; reason: string; evidence_reference: string; business_date: string; payer: string; summary: string; amount: string; purpose: CashPurpose; allocations: CashAllocationValues[] };
export function CashCorrectionDialog({ entry, onSaved, onClose, onDenied }: CashActionDialogProps) {
  const [form] = Form.useForm<Values>();
  const mode = Form.useWatch("mode", form) as Values["mode"] | undefined;
  const purpose = Form.useWatch("purpose", form) as CashPurpose | undefined;
  const mutation = useMutation(onDenied);
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const direction = (cashCents(entry.income) ?? 0n) > 0n ? "income" : "expense";
  const sourceReturn = entry.source_kind === "ACTUAL_RETURN" || entry.original_entry_id != null;
  const initialAllocations = (entry.allocations ?? []).flatMap(line => {
    const value = line.receivable_id ? `RECEIVABLE:${line.receivable_id}` : line.finance_approval_id ? `FINANCE_APPROVAL:${line.finance_approval_id}` : undefined;
    return value ? [{ target: { value, label: line.business?.label || "原业务关联" }, amount: line.amount ?? "" }] : [];
  });
  return <Modal open centered title="更正流水" width={760} footer={null} onCancel={() => { if (!mutation.pending) onClose(); }} mask={{ closable: false }} styles={{ body: { maxHeight: "70vh", overflowY: "auto" } }}>
    <Alert type="warning" showIcon title="仅用于纠正录入错误" description="真实退款请使用“登记实际退款”。更正会保留原记录，并同步核对关联业务。" style={{ marginBottom: 16 }} />
    <Typography.Paragraph>原流水 #{entry.id} · 版本 {entry.version}</Typography.Paragraph>
    <Form form={form} layout="vertical" disabled={mutation.pending} initialValues={{ mode: "VOID", bank_account_id: entry.bank_account_id ?? undefined, business_date: entry.business_date, payer: entry.payer, summary: entry.summary, amount: direction === "income" ? entry.income : entry.expense, purpose: entry.purpose ?? "BUSINESS", allocations: initialAllocations }} onFinish={values => void mutation.run(async () => {
      const replacement = !sourceReturn && values.mode === "REPLACE" ? { bank_account_id: values.bank_account_id, business_date: values.business_date, payer: values.payer.trim(), summary: values.summary.trim(), [direction]: values.amount, purpose: values.purpose, evidence_reference: values.evidence_reference.trim(), allocations: values.purpose === "BUSINESS" ? cashAllocationInputs(values.allocations ?? []) : [] } : null;
      const draft = { version: entry.version, reason: values.reason.trim(), evidence_reference: values.evidence_reference.trim(), replacement };
      const content = JSON.stringify(draft);
      if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
      return cashAdjustmentsApi.correct(entry.id, { ...draft, idempotency_key: attempt.current.key, replacement: replacement ? { ...replacement, idempotency_key: `replacement:${attempt.current.key}` } : null });
    }, onSaved)}>
      {sourceReturn ? <Typography.Paragraph>冲销后，请从原流水重新登记正确的退款或归还。</Typography.Paragraph> : <Form.Item name="mode" label="处理方式"><Select options={[{ value: "VOID", label: "冲销录错记录" }, { value: "REPLACE", label: "更正并生成替代记录" }]} /></Form.Item>}
      {!sourceReturn && mode === "REPLACE" && <>
        <BankAccountField disabled={mutation.pending} />
        <Form.Item name="purpose" label="资金用途" rules={[{ required: true }]}><Select options={cashPurposes.filter(item => item.direction === "both" || item.direction === direction).map(item => ({ value: item.value, label: item.label }))} onChange={() => form.setFieldValue("allocations", [])} /></Form.Item>
        <Form.Item name="business_date" label="更正后的实际收付日期" rules={[{ required: true }]}><DateInput /></Form.Item>
        <Form.Item name="amount" label="更正后的实际金额（元）" rules={moneyRules}><Input inputMode="decimal" /></Form.Item>
        <Form.Item name="payer" label="收付款人" rules={[{ required: true, whitespace: true }]}><Input maxLength={200} /></Form.Item>
        <Form.Item name="summary" label="摘要" rules={[{ required: true, whitespace: true }]}><Input maxLength={1000} /></Form.Item>
        {purpose === "BUSINESS" && <CashBusinessAllocations direction={direction} disabled={mutation.pending} onDenied={onDenied} />}
      </>}
      <Form.Item name="reason" label="更正原因" rules={[{ required: true, whitespace: true }]}><Input.TextArea rows={2} maxLength={1000} /></Form.Item>
      <Form.Item name="evidence_reference" label="更正依据" rules={[{ required: true, whitespace: true }]}><Input.TextArea rows={2} maxLength={1000} /></Form.Item>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} style={{ marginBottom: 12 }} />}
      <Space><Button type="primary" danger={mode !== "REPLACE"} htmlType="submit" aria-label="确认更正" loading={mutation.pending}>确认更正</Button><Button disabled={mutation.pending} onClick={onClose}>取消</Button></Space>
    </Form>
  </Modal>;
}
