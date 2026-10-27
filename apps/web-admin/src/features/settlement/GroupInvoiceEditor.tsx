import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Table, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";
import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { moneyRules, moneyTotal, newRequestKey } from "./validation";

type Fields = { invoice_no: string; issued_on: string; invoice_type?: string; invoice_serial_number?: string; is_tax_inclusive?: boolean; quantity?: string; unit_price?: string; amount: string; allocations: { batch_id: number; amount: string; customer_full_name?: string; taxpayer_id?: string; invoice_project_name?: string; tax_classification_code?: string }[] };
const optionalDecimal = { pattern: /^\d+(?:\.\d{1,4})?$/, message: "请输入非负数，最多保留四位小数" };

export function GroupInvoiceEditor({ groupId, onChanged, onDenied }: {
  groupId: number; onChanged: () => void; onDenied: (error: Error) => void;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/finance-groups/{group_id}", { params: { path: { group_id: groupId } }, signal })), [groupId]), { refreshOnPermissionsChanged: true });
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<Fields>();
  const [invoiceFile, setInvoiceFile] = useState<number | null>(null);
  const [taxRate, setTaxRate] = useState("");
  const [uploading, setUploading] = useState(false);
  const [fileRequired, setFileRequired] = useState(false);
  const attempt = useRef({ content: "", key: "" });
  const allowed = useRef(false);
  useLayoutEffect(() => { allowed.current = !!state.data?.can_create_invoice; return () => { allowed.current = false; }; }, [state.data]);
  const mutation = useMutation(error => { setOpen(false); state.deny(error); onDenied(error); });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const group = state.data;
  if (!group.can_create_invoice) return null;
  const positive = group.members.filter(member => /[1-9]/.test(String(member.current_target_amount)));
  const single = group.members.length === 1 && positive.length === 1;
  const save = (values: Fields) => {
    if (!allowed.current || mutation.pending || uploading) return;
    if (invoiceFile == null) { setFileRequired(true); return; }
    if (moneyTotal(values.allocations.map(line => line.amount)) !== moneyTotal([values.amount])) return;
    const body = {
      ...values,
      allocations: values.allocations.map(line => single ? { ...line, customer_full_name: line.customer_full_name?.trim(), taxpayer_id: line.taxpayer_id?.trim(), invoice_project_name: line.invoice_project_name?.trim() ?? "", tax_classification_code: line.tax_classification_code?.trim() ?? "" } : line),
      group_id: groupId,
      invoice_no: values.invoice_no.trim(),
      evidence_url: "",
      invoice_file_id: invoiceFile,
      invoice_type: values.invoice_type?.trim() ?? "",
      invoice_serial_number: values.invoice_serial_number?.trim() ?? "",
      quantity: values.quantity?.trim() || null,
      unit_price: values.unit_price?.trim() || null,
      is_tax_inclusive: values.is_tax_inclusive ?? null,
      ...(taxRate.trim() ? { tax_rate: taxRate.trim() } : {}),
    };
    const content = JSON.stringify(body);
    if (attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
    void mutation.run(() => result(erpApi.POST("/api/v1/annotation-projects/settlement/invoices/from-group", {
      body: { ...body, idempotency_key: attempt.current.key },
    })), () => { setOpen(false); state.reload(); onChanged(); });
  };
  return <>
    <Button type="primary" onClick={() => {
      form.resetFields(); form.setFieldsValue({ amount: String(group.current_target_amount), allocations: positive.map(member => ({ batch_id: member.batch_id, amount: String(member.current_target_amount), ...(single ? { customer_full_name: member.customer_full_name ?? "", taxpayer_id: member.taxpayer_id ?? "", invoice_project_name: member.invoice_project_name ?? "", tax_classification_code: member.tax_classification_code ?? "" } : {}) })) });
      setInvoiceFile(null); setFileRequired(false); setTaxRate(""); setOpen(true);
    }}>登记整组发票</Button>
    <Modal title={`验收组 #${groupId} · 登记发票`} open={open} width="min(900px, calc(100vw - 32px))" destroyOnHidden confirmLoading={mutation.pending} okButtonProps={{ disabled: uploading }} okText="登记发票" cancelText="取消" onOk={() => form.submit()} onCancel={() => !mutation.pending && !uploading && setOpen(false)}>
      <Typography.Paragraph>{group.customer_name} · 同一张发票关联以下全部验收，项目按分项金额归集。</Typography.Paragraph>
      <Table size="small" rowKey="batch_id" dataSource={group.members} pagination={false} scroll={{ x: 500 }} columns={[
        { title: "项目", dataIndex: "project_name" }, { title: "验收编号", dataIndex: "acceptance_no" },
        { title: "本次应开票金额（CNY）", dataIndex: "current_target_amount" },
      ]} />
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      <Form form={form} layout="vertical" disabled={mutation.pending} onFinish={save}>
        <Form.Item name="invoice_no" label="发票号码" rules={[{ required: true, whitespace: true }]}><Input maxLength={128} /></Form.Item>
        <Form.Item name="issued_on" label="开票日期" rules={[{ required: true }]}><DateInput /></Form.Item>
        <Form.Item name="invoice_serial_number" label="发票流水号" extra="与发票号码分别保存；未知时留空。"><Input maxLength={128} /></Form.Item>
        <Form.Item name="invoice_type" label="发票类型" extra="按实际发票填写；未知时留空。"><Input maxLength={32} /></Form.Item>
        <Form.Item name="is_tax_inclusive" label="是否含税" extra="按实际资料选择；未知时留空。"><Select allowClear options={[{ label: "含税", value: true }, { label: "不含税", value: false }]} /></Form.Item>
        <Form.Item name="quantity" label="数量" rules={[optionalDecimal]} extra="未知时留空。"><Input inputMode="decimal" /></Form.Item>
        <Form.Item name="unit_price" label="单价" rules={[optionalDecimal]} extra="未知时留空；符合条件时系统按含税金额推算。"><Input inputMode="decimal" /></Form.Item>
        <Form.Item name="amount" label="票面金额（CNY）" rules={moneyRules}><Input readOnly /></Form.Item>
        <Form.Item label="发票文件" extra="上传真实发票（PDF 或图片），不接受只填链接。">
          <ControlledFileUpload projectId={positive[0]?.project_id ?? 0} purpose="INVOICE" value={invoiceFile} disabled={mutation.pending} onPendingChange={setUploading} onDenied={onDenied} onChange={value => { setInvoiceFile(value); if (value != null) setFileRequired(false); }} />
          {fileRequired && <Alert type="error" showIcon title="请上传真实发票文件后确认开票" />}
        </Form.Item>
        <Form.Item label="开票税点（%）" extra="按实际资料填写；留空不默认按 6%。">
          <Input inputMode="decimal" value={taxRate} onChange={event => setTaxRate(event.target.value)} placeholder="例如 6" style={{ maxWidth: 200 }} />
        </Form.Item>
        <Form.List name="allocations">{fields => fields.map(field => <div key={field.key}>
          <Form.Item name={[field.name, "batch_id"]} hidden><Input /></Form.Item>
          <Form.Item name={[field.name, "amount"]} hidden><Input /></Form.Item>
          {single && <>
            <Typography.Paragraph>本次发票资料修改只作用于当前发票，不修改客户主数据。</Typography.Paragraph>
            <Form.Item name={[field.name, "customer_full_name"]} label="购买方名称" rules={[{ required: true, whitespace: true }]}><Input maxLength={200} /></Form.Item>
            <Form.Item name={[field.name, "taxpayer_id"]} label="购买方税号" rules={[{ required: true, whitespace: true }]}><Input maxLength={64} /></Form.Item>
            <Form.Item name={[field.name, "invoice_project_name"]} label="开票项目名称"><Input maxLength={200} placeholder="待补充" /></Form.Item>
            <Form.Item name={[field.name, "tax_classification_code"]} label="税收编码"><Input maxLength={64} placeholder="待补充" /></Form.Item>
          </>}
        </div>)}</Form.List>
      </Form>
    </Modal>
  </>;
}
