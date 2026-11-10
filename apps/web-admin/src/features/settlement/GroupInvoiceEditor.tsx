import { canEditField, canReadField, editablePayload, projectFinancialResponse } from "../../shared/finance/fieldAccess";
const Table = financeTable("invoice");
import { financeTable } from "../../shared/finance/FinanceTable";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Select, Tabs, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";
import { erpApi } from "../../shared/api/client";
import { result } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { moneyRules, moneyTotal, newRequestKey } from "./validation";

type Fields = {
  invoice_no: string; issued_on: string; invoice_type?: string; invoice_serial_number?: string;
  is_tax_inclusive?: boolean; quantity?: string; unit_price?: string; tax_rate?: string; amount: string;
  allocations: { batch_id: number; amount: string; customer_full_name?: string; taxpayer_id?: string; invoice_project_name?: string; tax_classification_code?: string }[];
};
type Props = { groupId: number; onChanged: () => void; onDenied: (error: Error) => void };
const optionalDecimal = { pattern: /^\d+(?:\.\d{1,4})?$/, message: "请输入非负数，最多保留四位小数" };
const taxRateRule = { validator: (_: unknown, value?: string) => !value?.trim() || (/^\d+(?:\.\d{1,2})?$/.test(value.trim()) && Number(value) <= 100) ? Promise.resolve() : Promise.reject(new Error("税率须在 0%—100% 之间，最多两位小数")) };

export function GroupInvoiceEditor(props: Props) {
  const [identityRevision, setIdentityRevision] = useState(0);
  useEffect(() => {
    const changed = () => setIdentityRevision(value => value + 1);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, changed);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, changed);
  }, []);
  // A form and its uploaded file belong to one record and one authenticated context.
  return <GroupInvoiceSession key={`${props.groupId}:${identityRevision}`} {...props} />;
}

function GroupInvoiceSession({ groupId, onChanged, onDenied }: Props) {
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET("/api/v1/annotation-projects/finance-groups/{group_id}", { params: { path: { group_id: groupId } }, signal })).then(value => projectFinancialResponse("invoice", value)), [groupId]));
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState("invoice");
  const [form] = Form.useForm<Fields>();
  const [invoiceFile, setInvoiceFile] = useState<number | null>(null);
  const [uploading, setUploading] = useState(false);
  const [validation, setValidation] = useState("");
  const attempt = useRef({ content: "", key: "" });
  const allowed = useRef(false);
  useLayoutEffect(() => { allowed.current = !!state.data?.can_create_invoice; return () => { allowed.current = false; }; }, [state.data]);
  const mutation = useMutation(error => { setOpen(false); state.deny(error); onDenied(error); });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const group = state.data;
  if (!group.can_create_invoice) return null;
  const positive = group.members.filter(member => member.batch_id != null && member.project_id != null && /[1-9]/.test(String(member.current_target_amount)));
  const single = positive.length === 1;
  const save = (values: Fields) => {
    if (!allowed.current || mutation.pending || uploading) return;
    const allocations = values.allocations.map((line, index) => {
      const member = positive[index];
      const overrides = Object.fromEntries((["customer_full_name", "taxpayer_id", "invoice_project_name", "tax_classification_code"] as const)
        .filter(key => line[key] !== undefined && line[key]?.trim() !== member[key]?.trim())
        .map(key => [key, line[key]?.trim()]));
      return { batch_id: line.batch_id, amount: line.amount, ...editablePayload(member.field_access, overrides) };
    });
    const buyersReadable = positive.every(member => ["customer_full_name", "taxpayer_id"].every(key => member.field_access?.[key]?.read === "full"));
    if (buyersReadable && new Set(values.allocations.map(line => JSON.stringify([line.customer_full_name?.trim(), line.taxpayer_id?.trim()]))).size !== 1) { setValidation("同一张发票的购买方名称和税号必须一致"); setTab("invoice"); return; }
    if (moneyTotal(allocations.map(line => line.amount)) !== moneyTotal([values.amount])) { setValidation("发票分配合计必须等于发票金额"); setTab("invoice"); return; }
    if (invoiceFile == null) { setValidation("请上传真实发票文件后确认开票"); setTab("invoice"); return; }
    setValidation("");
    const body = {
      allocations, group_id: groupId, amount: values.amount, issued_on: values.issued_on, invoice_no: values.invoice_no.trim(), invoice_file_id: invoiceFile,
      ...editablePayload(group.field_access, { invoice_type: values.invoice_type?.trim(), invoice_serial_number: values.invoice_serial_number?.trim(), quantity: values.quantity?.trim() || undefined, unit_price: values.unit_price?.trim() || undefined, is_tax_inclusive: values.is_tax_inclusive, tax_rate: values.tax_rate?.trim() || undefined }),
    };
    const content = JSON.stringify(body);
    if (attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
    void mutation.run(() => result(erpApi.POST("/api/v1/annotation-projects/settlement/invoices/from-group", {
      body: { ...body, idempotency_key: attempt.current.key },
    })), () => { setOpen(false); state.reload(); onChanged(); });
  };
  const projectTab = <Table aria-label="本次开票验收明细" size="small" rowKey="batch_id" dataSource={group.members} pagination={false} scroll={{ x: 650 }} columns={[
    { title: "项目", render: (_, member) => `${member.project_code ?? ""} ${member.project_name}`.trim() },
    { title: "系统验收编号", dataIndex: "acceptance_no" }, { title: "本次应开票金额（CNY）", dataIndex: "current_target_amount" },
    { title: "交付依据", render: (_, member) => member.evidence_file_id ? <FilePreviewLink fileId={member.evidence_file_id} label="查看截图" /> : "待补充" },
  ]} />;
  const invoiceTab = <>
    <Form.Item name="invoice_no" label="发票号码" rules={[{ required: true, whitespace: true }]}><Input maxLength={128} /></Form.Item>
    <Form.Item name="issued_on" label="开票日期" rules={[{ required: true }]}><DateInput /></Form.Item>
    {canEditField(group.field_access, "invoice_serial_number") && <Form.Item name="invoice_serial_number" label="发票流水号" extra="与发票号码分别保存；未知时留空。"><Input maxLength={128} /></Form.Item>}
    {canEditField(group.field_access, "invoice_type") && <Form.Item name="invoice_type" label="发票类型" extra="按实际发票填写；未知时留空。"><Input maxLength={32} /></Form.Item>}
    {canEditField(group.field_access, "is_tax_inclusive") && <Form.Item name="is_tax_inclusive" label="是否含税" extra="按实际资料选择；未知时留空。"><Select allowClear options={[{ label: "含税", value: true }, { label: "不含税", value: false }]} /></Form.Item>}
    {canEditField(group.field_access, "quantity") && <Form.Item name="quantity" label="数量" rules={[optionalDecimal]} extra="整票数量；未知时留空。"><Input inputMode="decimal" /></Form.Item>}
    {canEditField(group.field_access, "unit_price") && <Form.Item name="unit_price" label="单价" rules={[optionalDecimal]} extra="未知时留空；符合条件时系统按含税金额推算。"><Input inputMode="decimal" /></Form.Item>}
    <Form.Item name="amount" label="票面金额（CNY）" rules={moneyRules}><Input readOnly /></Form.Item>
    <Form.Item label="发票文件" extra="上传真实发票（PDF 或图片），不接受只填链接。">
      <ControlledFileUpload projectId={positive[0]?.project_id ?? 0} purpose="INVOICE" value={invoiceFile} disabled={mutation.pending} onPendingChange={setUploading} onDenied={onDenied} onChange={value => { setInvoiceFile(value); setValidation(""); }} />
    </Form.Item>
    {canEditField(group.field_access, "tax_rate") && <Form.Item name="tax_rate" label="开票税点（%）" rules={[taxRateRule]} extra="按实际资料填写；留空不默认按 6%。"><Input inputMode="decimal" placeholder="例如 6" style={{ maxWidth: 200 }} /></Form.Item>}
    <Typography.Paragraph>本次发票资料修改只作用于当前发票，不修改客户、项目或验收源数据。同一张发票的购买方名称和税号须一致。</Typography.Paragraph>
    <Form.List name="allocations">{fields => fields.map(field => {
      const member = positive[field.name];
      const label = (name: string) => single ? name : `${name}（${member.acceptance_no}）`;
      return <div key={field.key}>
        <Typography.Text strong>{member.project_name} · {member.acceptance_no} · CNY {String(member.current_target_amount)}</Typography.Text>
        <Form.Item name={[field.name, "batch_id"]} hidden><Input /></Form.Item>
        <Form.Item name={[field.name, "amount"]} hidden><Input /></Form.Item>
        {canReadField(member.field_access, "customer_full_name") && <Form.Item name={[field.name, "customer_full_name"]} label={label("购买方名称")}><Input readOnly={!canEditField(member.field_access, "customer_full_name")} maxLength={200} /></Form.Item>}
        {canReadField(member.field_access, "taxpayer_id") && <Form.Item name={[field.name, "taxpayer_id"]} label={label("购买方税号")}><Input readOnly={!canEditField(member.field_access, "taxpayer_id")} maxLength={64} /></Form.Item>}
        {canReadField(member.field_access, "invoice_project_name") && <Form.Item name={[field.name, "invoice_project_name"]} label={label("开票项目名称")}><Input readOnly={!canEditField(member.field_access, "invoice_project_name")} maxLength={200} placeholder="待补充" /></Form.Item>}
        {canReadField(member.field_access, "tax_classification_code") && <Form.Item name={[field.name, "tax_classification_code"]} label={label("税收编码")}><Input readOnly={!canEditField(member.field_access, "tax_classification_code")} maxLength={64} placeholder="待补充" /></Form.Item>}
      </div>;
    })}</Form.List>
  </>;
  return <>
    <Button type="primary" onClick={() => {
      form.resetFields();
      form.setFieldsValue({ amount: String(group.current_target_amount), allocations: positive.map(member => ({ batch_id: member.batch_id!, amount: String(member.current_target_amount), ...Object.fromEntries((["customer_full_name", "taxpayer_id", "invoice_project_name", "tax_classification_code"] as const).filter(key => canReadField(member.field_access, key)).map(key => [key, member[key] ?? undefined])) })) });
      attempt.current = { content: "", key: "" }; setInvoiceFile(null); setValidation(""); setTab("invoice"); setOpen(true);
    }}>登记整组发票</Button>
    <Modal title={`验收组 #${groupId} · 登记发票`} open={open} width="min(900px, calc(100vw - 32px))" destroyOnHidden confirmLoading={mutation.pending} okButtonProps={{ disabled: uploading }} okText="登记发票" cancelText="取消" onOk={() => form.submit()} onCancel={() => !mutation.pending && !uploading && setOpen(false)}>
      <Typography.Paragraph>{group.customer_name} · 同一张发票关联以下全部验收，项目按分项金额归集。</Typography.Paragraph>
      {(mutation.error || validation) && <Alert type="error" showIcon title={validation || mutation.error?.message} />}
      <Form form={form} layout="vertical" disabled={mutation.pending} onFinish={save} onFinishFailed={() => setTab("invoice")}>
        <Tabs activeKey={tab} onChange={setTab} items={[
          { key: "project", label: "项目与验收", children: projectTab },
          { key: "invoice", label: "开票信息", children: invoiceTab },
          { key: "receipts", label: "回款信息", children: <Alert type="info" showIcon title="本次尚未确认开票。确认开票不会登记实际回款或日记账收入。" /> },
          { key: "owners", label: "责任人", children: <><Descriptions bordered column={1} items={[{ key: "finance", label: "责任财务", children: "待确认" }]} /><Table aria-label="验收项目责任人" rowKey="batch_id" size="small" dataSource={group.members} pagination={false} columns={[{ title: "项目", dataIndex: "project_name" }, { title: "系统验收编号", dataIndex: "acceptance_no" }, { title: "PM", dataIndex: "pm_name", render: value => value || "待补充" }, { title: "前PM", render: () => "待补充" }, { title: "带教PM", dataIndex: "mentor_pm_name", render: value => value?.trim() || "未设置" }]} /></> },
        ]} />
      </Form>
    </Modal>
  </>;
}
