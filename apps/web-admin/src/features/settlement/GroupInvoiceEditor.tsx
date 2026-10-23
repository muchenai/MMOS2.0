import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Table, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { moneyRules, moneyTotal, newRequestKey } from "./validation";

type Fields = { invoice_no: string; issued_on: string; evidence_url: string; amount: string; allocations: { batch_id: number; amount: string; due_date: string }[] };

export function GroupInvoiceEditor({ groupId, onChanged, onDenied }: {
  groupId: number; onChanged: () => void; onDenied: (error: Error) => void;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/finance-groups/{group_id}", { params: { path: { group_id: groupId } }, signal })), [groupId]), { refreshOnPermissionsChanged: true });
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<Fields>();
  const attempt = useRef({ content: "", key: "" });
  const allowed = useRef(false);
  useLayoutEffect(() => { allowed.current = !!state.data?.can_create_invoice; return () => { allowed.current = false; }; }, [state.data]);
  const mutation = useMutation(error => { setOpen(false); state.deny(error); onDenied(error); });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const group = state.data;
  if (!group.can_create_invoice) return null;
  const positive = group.members.filter(member => /[1-9]/.test(String(member.current_target_amount)));
  const save = (values: Fields) => {
    if (!allowed.current || mutation.pending) return;
    if (moneyTotal(values.allocations.map(line => line.amount)) !== moneyTotal([values.amount])) return;
    const body = { ...values, group_id: groupId, invoice_no: values.invoice_no.trim() };
    const content = JSON.stringify(body);
    if (attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
    void mutation.run(() => result(erpApi.POST("/api/v1/annotation-projects/settlement/invoices/from-group", {
      body: { ...body, idempotency_key: attempt.current.key },
    })), () => { setOpen(false); state.reload(); onChanged(); });
  };
  return <>
    <Button type="primary" onClick={() => {
      form.resetFields(); form.setFieldsValue({ amount: String(group.current_target_amount), allocations: positive.map(member => ({ batch_id: member.batch_id, amount: String(member.current_target_amount), due_date: "" })) });
      setOpen(true);
    }}>登记整组发票</Button>
    <Modal title={`验收组 #${groupId} · 登记发票`} open={open} width="min(900px, calc(100vw - 32px))" destroyOnHidden confirmLoading={mutation.pending} okText="登记发票" cancelText="取消" onOk={() => form.submit()} onCancel={() => !mutation.pending && setOpen(false)}>
      <Typography.Paragraph>{group.customer_name} · 同一张发票关联以下全部验收，项目按分项金额归集。</Typography.Paragraph>
      <Table size="small" rowKey="batch_id" dataSource={group.members} pagination={false} scroll={{ x: 500 }} columns={[
        { title: "项目", dataIndex: "project_name" }, { title: "验收编号", dataIndex: "acceptance_no" },
        { title: "本次应开票金额（CNY）", dataIndex: "current_target_amount" },
      ]} />
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      <Form form={form} layout="vertical" disabled={mutation.pending} onFinish={save}>
        <Form.Item name="invoice_no" label="发票号码" rules={[{ required: true, whitespace: true }]}><Input maxLength={128} /></Form.Item>
        <Form.Item name="issued_on" label="开票日期" rules={[{ required: true }]}><DateInput /></Form.Item>
        <Form.Item name="amount" label="票面金额（CNY）" rules={moneyRules}><Input readOnly /></Form.Item>
        <Form.Item name="evidence_url" label="凭证链接" rules={[{ required: true, whitespace: true }, { type: "url" }]}><Input maxLength={2000} /></Form.Item>
        <Form.List name="allocations">{fields => fields.map((field, index) => <div key={field.key}>
          <Form.Item name={[field.name, "batch_id"]} hidden><Input /></Form.Item>
          <Form.Item name={[field.name, "amount"]} hidden><Input /></Form.Item>
          <Form.Item name={[field.name, "due_date"]} label={`${positive[index]?.project_name} · ${positive[index]?.acceptance_no} 到期日`} rules={[{ required: true }]}><DateInput /></Form.Item>
        </div>)}</Form.List>
      </Form>
    </Modal>
  </>;
}
