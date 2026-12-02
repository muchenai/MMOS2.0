import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Descriptions, Form, Input, Modal, Space, type ButtonProps } from "antd";
import { DateInput, reasonTextAreaProps } from "@mmos/ui";
import type { Capabilities, Project, Schema } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { useMutation } from "../projects/useResource";
import { settlementApi, type Acceptance } from "./api";
import { ProjectSelect } from "./ProjectSelect";
import { AcceptanceTaxFields } from "./AcceptanceTax";
import { moneyRules, taxValues, type TaxFields } from "./validation";

type Props = { batch?: Acceptance; projectId?: number; allowed?: boolean; capabilities?: Capabilities; projectSource?: Pick<Project, "project_code" | "project_name" | "customer_name" | "pm_name">; triggerLabel?: string; triggerType?: ButtonProps["type"]; onChanged: (batch?: Acceptance) => void; onDenied: (error: Error) => void };
export function AcceptanceEditor({ batch, projectId, allowed = true, projectSource, triggerLabel, triggerType, onChanged, onDenied }: Props) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<Schema["AcceptanceCreate"]>();
  const mutation = useMutation(onDenied);
  const canSave = allowed && (!batch || batch.can_edit);
  const saveAuthority = useRef(canSave);
  useLayoutEffect(() => { saveAuthority.current = canSave; return () => { saveAuthority.current = false; }; }, [canSave]);
  if (open && !canSave) setOpen(false);
  if (!canSave) return null;
  return <><Button type={triggerType} onClick={() => { form.setFieldsValue(batch ? { ...batch } : { project_id: projectId, is_final: false, material_url: "" }); setOpen(true); }}>{triggerLabel ?? (batch ? "编辑批次" : "新增验收批次")}</Button>
    <Modal title={batch ? `编辑第 ${batch.sequence} 批验收` : triggerLabel ?? "新增验收批次"} open={open} destroyOnHidden confirmLoading={mutation.pending} okText="保存" cancelText="取消" cancelButtonProps={{ disabled: mutation.pending }} closable={!mutation.pending} mask={{ closable: !mutation.pending }} keyboard={!mutation.pending} onCancel={() => !mutation.pending && setOpen(false)} onOk={() => form.submit()}>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {projectSource && <Descriptions size="small" column={1} items={[{ key: "project", label: "项目", children: `${projectSource.project_code} · ${projectSource.project_name}` }, { key: "customer", label: "客户", children: projectSource.customer_name }, { key: "pm", label: "PM", children: projectSource.pm_name }]} />}
      <Form form={form} layout="vertical" disabled={mutation.pending} onFinish={(values) => { if (saveAuthority.current) void mutation.run(() => batch ? settlementApi.updateAcceptance(batch.acceptance_id, { ...taxValues(values), title: values.title, delivery_scope: values.delivery_scope, amount: values.amount, material_url: values.material_url ?? "", is_final: values.is_final, version: batch.version, acceptance_url: "", quantity_description: "", remarks: "" }) : settlementApi.createAcceptance({ ...values, project_id: projectId ?? values.project_id, acceptance_url: "", quantity_description: "", remarks: "" }), (result) => { setOpen(false); form.resetFields(); onChanged(result); }); }}>
        {!batch && !projectId && <Form.Item name="project_id" label="项目" rules={[{ required: true }]}><ProjectSelect /></Form.Item>}
        {!batch && projectId && <Form.Item hidden name="project_id"><Input /></Form.Item>}
        <Form.Item name="title" label="批次名称" rules={[{ required: true, whitespace: true }]}><Input maxLength={200} /></Form.Item>
        <Form.Item name="delivery_scope" label="交付范围" rules={[{ required: true, whitespace: true }]}><Input.TextArea rows={3} /></Form.Item>
        <Form.Item name="amount" label="验收金额（元）" extra="仅填写本批次金额，最终批次不要重复计入前期金额。" rules={moneyRules}><Input inputMode="decimal" /></Form.Item>
        <AcceptanceTaxFields />
        <Form.Item name="material_url" label="交付材料链接" rules={[{ type: "url" }]}><Input maxLength={2000} /></Form.Item>
        <Form.Item name="is_final" valuePropName="checked"><Checkbox>最终验收批次</Checkbox></Form.Item>
      </Form>
    </Modal></>;
}
export function AcceptanceActions({ batch, capabilities, onChanged, onDenied }: Props & { batch: Acceptance }) {
  const [action, setAction] = useState<"approve" | "return" | "confirm" | "customer_return" | "void" | null>(null);
  const [form] = Form.useForm<TaxFields & { reason: string; evidence_url: string; confirmed_on: string }>();
  const mutation = useMutation((error) => { setAction(null); onDenied(error); });
  const open = (value: typeof action) => { form.resetFields(); form.setFieldsValue(taxValues(batch)); setAction(value); };
  const can = (code: string, granted: boolean) => canUseObjectAction(capabilities, `annotation.${code}`, granted);
  const permitted = (value: typeof action) => value === "approve" ? can("approve_acceptance", batch.can_approve) : value === "return" ? can("return_acceptance", batch.can_return) : value === "confirm" ? can("confirm_acceptance", batch.can_confirm) : value === "customer_return" ? can("return_customer_acceptance", batch.can_customer_return) : value === "void" ? can("void_acceptance", batch.can_void) : false;
  const permittedAction = action && permitted(action) ? action : null;
  const saveAuthority = useRef(permittedAction);
  useLayoutEffect(() => { saveAuthority.current = permittedAction; return () => { saveAuthority.current = null; }; }, [permittedAction]);
  if (action && !permitted(action)) setAction(null);
  const title = action === "approve" ? "内部审核通过" : action === "return" ? "内部审核退回" : action === "confirm" ? "登记客户确认" : action === "customer_return" ? "登记客户退回" : "作废批次";
  const save = (values: TaxFields & { reason: string; evidence_url: string; confirmed_on: string }) => {
    if (!action || saveAuthority.current !== action) return;
    void mutation.run(() => action === "approve" || action === "return" ? settlementApi.review(batch.acceptance_id, { ...(action === "approve" ? taxValues(values) : {}), version: batch.version, approve: action === "approve", reason: values.reason ?? "" }) : action === "confirm" || action === "customer_return" ? settlementApi.confirm(batch.acceptance_id, { version: batch.version, accepted: action === "confirm", evidence_url: values.evidence_url ?? "", confirmed_on: values.confirmed_on || null, reason: values.reason ?? "" }) : settlementApi.void(batch.acceptance_id, { version: batch.version, reason: values.reason }), () => { setAction(null); onChanged(); });
  };
  return <><Space wrap>
    {can("edit_acceptance", batch.can_edit) && <AcceptanceEditor allowed={can("edit_acceptance", batch.can_edit)} batch={batch} onChanged={onChanged} onDenied={onDenied} />}
    {can("submit_acceptance", batch.can_submit) && <Button loading={mutation.pending} onClick={() => { if (can("submit_acceptance", batch.can_submit)) void mutation.run(() => settlementApi.submit(batch.acceptance_id, { version: batch.version }), onChanged); }}>提交验收</Button>}
    {permitted("approve") && <Button onClick={() => open("approve")}>内部审核通过</Button>}
    {permitted("return") && <Button onClick={() => open("return")}>内部审核退回</Button>}
    {permitted("confirm") && <Button onClick={() => open("confirm")}>登记客户确认</Button>}
    {permitted("customer_return") && <Button onClick={() => open("customer_return")}>登记客户退回</Button>}
    {permitted("void") && <Button danger onClick={() => open("void")}>作废批次</Button>}
  </Space>{mutation.error && !action && <Alert type="error" title={mutation.error.message} />}
    <Modal title={title} open={action !== null && permitted(action)} destroyOnHidden confirmLoading={mutation.pending} okText="确认" cancelText="取消" onCancel={() => setAction(null)} onOk={() => form.submit()}>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" onFinish={save}>
        {action === "approve" && <AcceptanceTaxFields required />}
        {action === "confirm" && <>
          <Form.Item name="evidence_url" label="客户确认凭证链接" rules={[{ required: true }, { type: "url" }]}><Input /></Form.Item>
          <Form.Item name="confirmed_on" label="客户确认日期" rules={[{ required: true }]}><DateInput /></Form.Item></>}
        <Form.Item name="reason" label="说明 / 退回原因" rules={[{ required: action === "void" || action === "return" || action === "customer_return", whitespace: true }]}><Input.TextArea {...reasonTextAreaProps} /></Form.Item>
      </Form>
    </Modal></>;
}
