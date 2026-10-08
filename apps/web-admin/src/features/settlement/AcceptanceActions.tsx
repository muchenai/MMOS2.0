import { useState } from "react";
import { Alert, Button, Checkbox, Form, Input, Modal, Space } from "antd";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { settlementApi, type Acceptance } from "./api";
import { ProjectSelect } from "./ProjectSelect";
import { moneyRules } from "./validation";

type Props = { batch?: Acceptance; projectId?: number; onChanged: () => void; onDenied: (error: Error) => void };
export function AcceptanceEditor({ batch, projectId, onChanged, onDenied }: Props) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<Schema["AcceptanceCreate"]>();
  const mutation = useMutation(onDenied);
  return <><Button onClick={() => { form.setFieldsValue(batch ? { ...batch } : { project_id: projectId, is_final: false, material_url: "" }); setOpen(true); }}>{batch ? "编辑批次" : "新增验收批次"}</Button>
    <Modal title={batch ? `编辑第 ${batch.sequence} 批验收` : "新增验收批次"} open={open} destroyOnHidden confirmLoading={mutation.pending} okText="保存" cancelText="取消" onCancel={() => setOpen(false)} onOk={() => form.submit()}>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" onFinish={(values) => void mutation.run(() => batch ? settlementApi.updateAcceptance(batch.acceptance_id, { title: values.title, delivery_scope: values.delivery_scope, amount: values.amount, material_url: values.material_url ?? "", is_final: values.is_final, version: batch.version, acceptance_url: "", quantity_description: "", remarks: "" }) : settlementApi.createAcceptance({ ...values, acceptance_url: "", quantity_description: "", remarks: "" }), () => { setOpen(false); form.resetFields(); onChanged(); })}>
        {!batch && !projectId && <Form.Item name="project_id" label="项目" rules={[{ required: true }]}><ProjectSelect /></Form.Item>}
        {!batch && projectId && <Form.Item hidden name="project_id"><Input /></Form.Item>}
        <Form.Item name="title" label="批次名称" rules={[{ required: true, whitespace: true }]}><Input maxLength={200} /></Form.Item>
        <Form.Item name="delivery_scope" label="交付范围" rules={[{ required: true, whitespace: true }]}><Input.TextArea rows={3} /></Form.Item>
        <Form.Item name="amount" label="验收金额（CNY）" extra="仅填写本批次金额，最终批次不要重复计入前期金额。" rules={moneyRules}><Input inputMode="decimal" /></Form.Item>
        <Form.Item name="material_url" label="交付材料链接" rules={[{ type: "url" }]}><Input maxLength={2000} /></Form.Item>
        <Form.Item name="is_final" valuePropName="checked"><Checkbox>最终验收批次</Checkbox></Form.Item>
      </Form>
    </Modal></>;
}
export function AcceptanceActions({ batch, onChanged, onDenied }: Props & { batch: Acceptance }) {
  const [action, setAction] = useState<"review" | "confirm" | "void" | null>(null);
  const [form] = Form.useForm<{ approve: boolean; accepted: boolean; reason: string; evidence_url: string; confirmed_on: string }>();
  const mutation = useMutation(onDenied);
  const open = (value: typeof action) => { form.resetFields(); setAction(value); };
  const positive = Form.useWatch(action === "review" ? "approve" : "accepted", form);
  return <><Space wrap>
    {batch.can_edit && <AcceptanceEditor batch={batch} onChanged={onChanged} onDenied={onDenied} />}
    {batch.can_submit && <Button loading={mutation.pending} onClick={() => void mutation.run(() => settlementApi.submit(batch.acceptance_id, { version: batch.version }), onChanged)}>提交验收</Button>}
    {batch.can_review && <Button onClick={() => open("review")}>PMO 内部审核</Button>}
    {batch.can_confirm && <Button onClick={() => open("confirm")}>登记客户确认</Button>}
    {batch.can_void && <Button danger onClick={() => open("void")}>作废批次</Button>}
  </Space>{mutation.error && !action && <Alert type="error" title={mutation.error.message} />}
    <Modal title={action === "review" ? "PMO 内部审核" : action === "confirm" ? "登记客户确认" : "作废批次"} open={action !== null} destroyOnHidden confirmLoading={mutation.pending} okText="确认" cancelText="取消" onCancel={() => setAction(null)} onOk={() => form.submit()}>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" initialValues={{ approve: true, accepted: true }} onFinish={(values) => void mutation.run(() => action === "review" ? settlementApi.review(batch.acceptance_id, { version: batch.version, approve: values.approve, reason: values.reason ?? "" }) : action === "confirm" ? settlementApi.confirm(batch.acceptance_id, { version: batch.version, accepted: values.accepted, evidence_url: values.evidence_url ?? "", confirmed_on: values.confirmed_on || null, reason: values.reason ?? "" }) : settlementApi.void(batch.acceptance_id, { version: batch.version, reason: values.reason }), () => { setAction(null); onChanged(); })}>
        {action === "review" && <Form.Item name="approve" valuePropName="checked"><Checkbox>内部审核通过（取消勾选退回返工）</Checkbox></Form.Item>}
        {action === "confirm" && <><Form.Item name="accepted" valuePropName="checked"><Checkbox>客户确认通过（取消勾选退回返工）</Checkbox></Form.Item>
          <Form.Item name="evidence_url" label="客户确认凭证链接" rules={[{ required: positive !== false }, { type: "url" }]}><Input /></Form.Item>
          <Form.Item name="confirmed_on" label="客户确认日期" rules={[{ required: positive !== false }]}><Input type="date" /></Form.Item></>}
        <Form.Item name="reason" label="说明 / 退回原因" rules={[{ required: action === "void" || positive === false, whitespace: true }]}><Input.TextArea /></Form.Item>
      </Form>
    </Modal></>;
}
