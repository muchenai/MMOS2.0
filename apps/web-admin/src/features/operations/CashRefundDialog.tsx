import { useRef } from "react";
import { Alert, Button, Form, Input, Modal, Space, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { BankAccountField } from "../banking/BankAccountField";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { canReadField } from "../../shared/finance/fieldAccess";
import { useMutation } from "../projects/useResource";
import { moneyRules } from "../settlement/validation";
import { cashAdjustmentsApi } from "./cashAdjustmentsApi";
import type { CashActionDialogProps } from "./CashEntryActions";
import type { Schema } from "../projects/api";
import { cashCents, cashInputCents } from "./cashMoney";

export function CashRefundDialog({ entry, kind, onSaved, onClose, onDenied }: CashActionDialogProps & { kind: "REFUND" | "LOAN_REPAYMENT" }) {
  const [form] = Form.useForm<Schema["CashRefundInput"]>();
  const mutation = useMutation(onDenied);
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const availableKey = kind === "REFUND" ? "refundable_amount" : "repayable_amount";
  const available = entry.field_access?.[availableKey]?.read === "full" ? cashCents(entry[availableKey]) : null;
  const approvalLines = (entry.allocations ?? []).filter(line =>
    line.finance_approval_id && ((line.business?.approval_type ?? line.category) === "LOAN_REQUEST") === (kind === "LOAN_REPAYMENT"),
  );
  return <Modal open centered title={kind === "REFUND" ? "登记退款" : "登记借款归还"} width={680} footer={null} onCancel={() => { if (!mutation.pending) onClose(); }} mask={{ closable: false }} styles={{ body: { maxHeight: "70vh", overflowY: "auto" } }}>
    <Typography.Paragraph>原流水 #{entry.id} · 本次按实际资金发生日期登记。</Typography.Paragraph>
    {canReadField(entry.field_access, availableKey) && <Typography.Paragraph>可登记金额：{entry[availableKey] ?? "—"} 元</Typography.Paragraph>}
    <Form form={form} layout="vertical" disabled={mutation.pending} initialValues={{ return_allocations: approvalLines.map(line => ({ original_allocation_id: line.id, amount: "" })) }} onFinish={values => void mutation.run(async () => {
      const lines = (values.return_allocations ?? []).filter(line => line.amount !== "" && line.amount != null);
      if (approvalLines.length && lines.reduce((total, line) => total + (cashInputCents(String(line.amount)) ?? 0n), 0n) !== cashInputCents(String(values.amount))) throw new Error("退款分配合计必须等于本次实际金额");
      const body = { ...values, return_allocations: lines, version: entry.version, kind };
      const content = JSON.stringify(body);
      if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
      return cashAdjustmentsApi.refund(entry.id, { ...body, idempotency_key: attempt.current.key });
    }, onSaved)}>
      <BankAccountField disabled={mutation.pending} />
      <Form.Item name="business_date" label="实际收付日期" rules={[{ required: true }]}><DateInput /></Form.Item>
      <Form.Item name="amount" label="实际金额（元）" validateFirst rules={[...moneyRules, { validator: async (_, value) => {
        const amount = cashInputCents(value);
        if (available !== null && amount !== null && amount > available) throw new Error(kind === "REFUND" ? "实际金额不能超过剩余可退金额" : "实际金额不能超过剩余可还金额");
      } }]}><Input inputMode="decimal" /></Form.Item>
      {approvalLines.length > 0 && <><Typography.Title level={5}>退回原付款分配</Typography.Title><Form.List name="return_allocations">{fields => fields.map(field => <div className="cash-allocation" key={field.key}>
        <Typography.Paragraph>{approvalLines[field.name]?.business?.label || "原审批付款"}</Typography.Paragraph>
        <Form.Item name={[field.name, "original_allocation_id"]} hidden><Input /></Form.Item>
        <Form.Item name={[field.name, "amount"]} label="退款分配金额（元）" rules={[{ validator: async (_, value) => { if (value != null && String(value).trim() !== "" && (cashInputCents(String(value)) ?? 0n) <= 0n) throw new Error("请输入正数金额，不支持前导零，最多 12 位整数和 2 位小数"); } }]}><Input inputMode="decimal" placeholder="未退回的分项留空" /></Form.Item>
      </div>)}</Form.List></>}
      <Form.Item name="summary" label="摘要" rules={[{ required: true, whitespace: true }]}><Input maxLength={1000} /></Form.Item>
      <Form.Item name="reason" label="处理原因" rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={1000} rows={2} /></Form.Item>
      <Form.Item name="evidence_reference" label="收付依据" rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={1000} rows={2} /></Form.Item>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} style={{ marginBottom: 12 }} />}
      <Space><Button type="primary" htmlType="submit" aria-label="确认实际收付" loading={mutation.pending}>确认实际收付</Button><Button onClick={onClose} disabled={mutation.pending}>取消</Button></Space>
    </Form>
  </Modal>;
}
