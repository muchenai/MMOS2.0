import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Drawer, Form, Input, Modal, Space, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { useMutation } from "../projects/useResource";
import { newRequestKey } from "../settlement/validation";
import { cashApi, type CashEntry } from "./cashApi";

type Values = { business_date: string; payer: string; summary: string; income: string; expense: string; is_opening: boolean; remarks: string; allocations: { id?: string; category: string; object_key: string; amount: string }[] };
const amountRules = [{ required: true, message: "请填写金额，无收支填0" }, { pattern: /^\d{1,16}(\.\d{1,2})?$/, message: "请输入非负金额，最多两位小数" }];

export function CashJournalEditor({ entry, open, onClose, onSaved, canManage, onDenied }: { entry?: CashEntry; open: boolean; onClose: () => void; onSaved: () => void; canManage: boolean; onDenied?: (error: Error) => void }) {
  const [form] = Form.useForm<Values>();
  const mutation = useMutation(onDenied);
  const [validation, setValidation] = useState("");
  const requestKey = useRef("");
  const authority = useRef(canManage);
  useLayoutEffect(() => { authority.current = canManage; return () => { authority.current = false; }; }, [canManage]);
  useEffect(() => {
    if (!open || !canManage) return;
    requestKey.current = newRequestKey();
    form.resetFields();
    form.setFieldsValue(entry ? { ...entry } : { income: "0.00", expense: "0.00", payer: "", remarks: "", is_opening: false, allocations: [] });
  }, [open, entry, form, canManage]);
  if (!canManage) return null;
  return <Drawer title={entry ? `更正日记账 #${entry.id} · 版本 ${entry.version}` : "新增现金流水"} open={open} onClose={mutation.pending ? undefined : onClose} size={640} destroyOnHidden extra={<Button type="primary" loading={mutation.pending} onClick={() => form.submit()}>保存日记账</Button>}>
    {(mutation.error || validation) && <Alert type="error" showIcon title={mutation.error?.message ?? validation} style={{ marginBottom: 16 }} />}
    <Form form={form} layout="vertical" onFinish={(values) => {
      if (!authority.current) return;
      setValidation("");
      if (Number(values.income) > 0 && Number(values.expense) > 0) { setValidation("一笔流水不能同时登记收入与支出"); return; }
      const body = { ...values, allocations: (values.allocations ?? []).map((line) => ({ ...line, category: line.category ?? "", object_key: line.object_key ?? "" })) };
      void mutation.run(() => entry ? cashApi.update(entry.id, { ...body, version: entry.version }) : cashApi.create({ ...body, idempotency_key: requestKey.current }), () => { onSaved(); onClose(); });
    }}>
      <Form.Item name="business_date" label="业务发生日期" rules={[{ required: true, message: "请选择业务发生日期" }]}><DateInput /></Form.Item>
      <Form.Item name="summary" label="摘要" rules={[{ required: true, whitespace: true, message: "请填写摘要" }]}><Input maxLength={1000} /></Form.Item>
      <Form.Item name="payer" label="收付款人"><Input maxLength={200} placeholder="未填写时保留独立分组" /></Form.Item>
      <div className="cash-form-amounts"><Form.Item name="income" label="收入（元）" rules={amountRules}><Input inputMode="decimal" /></Form.Item><Form.Item name="expense" label="支出（元）" rules={amountRules}><Input inputMode="decimal" /></Form.Item></div>
      <Form.Item name="is_opening" valuePropName="checked"><Checkbox>期初记录（不计入实际收支）</Checkbox></Form.Item>
      <Typography.Title level={5}>业务分配</Typography.Title>
      <Typography.Paragraph type="secondary">按关联类型和对象登记分配。超分配会将整笔支出标记为关联待核对，现金金额仍保留。</Typography.Paragraph>
      <Form.List name="allocations">{(fields, { add, remove }) => <>{fields.map((field) => <div className="cash-allocation" key={field.key}>
        <Form.Item name={[field.name, "id"]} hidden><Input /></Form.Item>
        <Form.Item name={[field.name, "category"]} label="关联类型"><Input maxLength={200} /></Form.Item>
        <Form.Item name={[field.name, "object_key"]} label="关联对象"><Input maxLength={300} /></Form.Item>
        <Form.Item name={[field.name, "amount"]} label="分配金额（元）" rules={amountRules}><Input inputMode="decimal" /></Form.Item>
        <Button danger onClick={() => remove(field.name)}>移除此分配</Button>
      </div>)}<Button onClick={() => add({ category: "", object_key: "", amount: "0.00" })}>添加业务分配</Button></>}</Form.List>
      <Form.Item name="remarks" label="备注" style={{ marginTop: 24 }}><Input.TextArea maxLength={10000} rows={3} /></Form.Item>
    </Form>
  </Drawer>;
}

export function CashVoidButton({ entry, onSaved, onDenied }: { entry: CashEntry; onSaved: () => void; onDenied?: (error: Error) => void }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const mutation = useMutation(onDenied);
  return <><Button danger onClick={() => setOpen(true)}>作废</Button><Modal title={`作废日记账 #${entry.id}`} open={open} onCancel={() => { if (!mutation.pending) setOpen(false); }} footer={<Space><Button disabled={mutation.pending} onClick={() => setOpen(false)}>取消</Button><Button danger type="primary" disabled={!reason.trim()} loading={mutation.pending} onClick={() => { void mutation.run(() => cashApi.void(entry.id, { version: entry.version, reason }), () => { setOpen(false); onSaved(); }); }}>确认作废</Button></Space>}>
    <Typography.Paragraph>作废后不再计入实际收支，原记录与历史版本保留。</Typography.Paragraph>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Input.TextArea aria-label="作废原因" value={reason} onChange={(event) => setReason(event.target.value)} maxLength={1000} placeholder="填写作废原因" />
  </Modal></>;
}
