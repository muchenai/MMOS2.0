import { canEditField, editablePayload } from "../../shared/finance/fieldAccess";
import { useResource } from "../projects/useResource";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Space, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import { useMutation } from "../projects/useResource";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";
import { settlementApi, type Receipt } from "./api";
import { ProjectSelect } from "./ProjectSelect";
import { SourceSelect } from "./SourceSelect";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { moneyRules, moneyTotal, newRequestKey } from "./validation";

type EditorProps = { projectId?: number; kind: "invoice" | "receipt"; receipt?: Receipt; allowed?: boolean; canAllocate?: boolean; onChanged: () => void; onDenied: (error: Error) => void };
type Fields = { project_id: number; amount: string; invoice_no: string; issued_on: string; invoice_type?: string; invoice_serial_number?: string; is_tax_inclusive?: boolean; tax_rate?: string; quantity?: string; unit_price?: string; allocations: { batch_id: number; amount: string }[] };
const optionalDecimal = { pattern: /^\d+(?:\.\d{1,4})?$/, message: "请输入非负数，最多保留四位小数" };

/** Receipt writes now use the journal or the invoice cumulative-receipt command. */
export function FinanceEditor(props: EditorProps) {
  return props.kind === "invoice" ? <InvoiceEditor {...props} /> : null;
}

function InvoiceEditor({ allowed = true, projectId: fixedProjectId, onChanged, onDenied }: EditorProps) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<Fields>();
  const [validation, setValidation] = useState("");
  const [invoiceFile, setInvoiceFile] = useState<number | null>(null);
  const [invoiceFileProject, setInvoiceFileProject] = useState<number>();
  const [uploading, setUploading] = useState(false);
  const attempt = useRef<{ content: string; key: string } | null>(null);
  const mutation = useMutation(error => { setOpen(false); onDenied(error); });
  const watchedProjectId = Form.useWatch("project_id", form);
  const projectId = fixedProjectId ?? watchedProjectId;
  const options = useResource(useCallback((signal: AbortSignal) => projectId && open ? settlementApi.invoiceOptions({ project_id: projectId, offset: 0, limit: 20 }, signal) : Promise.resolve(undefined), [projectId, open]), { refreshOnPermissionsChanged: true });
  const fieldAccess = options.data?.field_access;
  const fieldsReady = ["invoice_no", "issued_on", "amount", "invoice_file"].every(key => canEditField(fieldAccess, key));
  const saveAuthority = useRef(allowed);
  useEffect(() => { const close = () => { saveAuthority.current = false; setOpen(false); form.resetFields(); }; window.addEventListener(PERMISSIONS_CHANGED_EVENT, close); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close); }, [form]);
  useLayoutEffect(() => { saveAuthority.current = allowed; return () => { saveAuthority.current = false; }; }, [allowed]);
  if (open && !allowed) setOpen(false);
  if (!allowed) return null;
  const save = (values: Fields) => {
    if (!saveAuthority.current || !fieldsReady) return;
    if (uploading || invoiceFile == null || invoiceFileProject !== projectId) { setValidation("请上传当前项目的真实发票文件后确认开票"); return; }
    const allocations = values.allocations ?? [];
    if (moneyTotal(allocations.map(row => row.amount)) !== moneyTotal([values.amount])) { setValidation("发票分配合计必须等于发票金额"); return; }
    if (new Set(allocations.map(row => row.batch_id)).size !== allocations.length) { setValidation("同一来源请合并为一行"); return; }
    setValidation("");
    const content = JSON.stringify({ values, invoiceFile });
    if (!attempt.current || attempt.current.content !== content) attempt.current = { content, key: newRequestKey() };
    void mutation.run(() => settlementApi.createInvoice({
      project_id: fixedProjectId ?? values.project_id, amount: values.amount, issued_on: values.issued_on, invoice_no: values.invoice_no,
      invoice_file_id: invoiceFile,
      ...editablePayload(fieldAccess, { invoice_type: values.invoice_type?.trim(), invoice_serial_number: values.invoice_serial_number?.trim(), is_tax_inclusive: values.is_tax_inclusive, tax_rate: values.tax_rate?.trim() || undefined, quantity: values.quantity?.trim() || undefined, unit_price: values.unit_price?.trim() || undefined }),
      idempotency_key: attempt.current!.key, allocations: allocations.map(row => ({ batch_id: row.batch_id, amount: row.amount })),
    }), () => { setOpen(false); attempt.current = null; onChanged(); });
  };
  return <><Button onClick={() => { form.resetFields(); form.setFieldsValue({ project_id: fixedProjectId, allocations: [] }); setInvoiceFile(null); setValidation(""); setOpen(true); }}>登记发票</Button>
    <Modal width={780} title="登记发票" open={open && allowed} destroyOnHidden confirmLoading={mutation.pending} okButtonProps={{ disabled: uploading || !fieldsReady }} okText="保存" cancelText="取消" onCancel={() => { if (!uploading && !mutation.pending) setOpen(false); }} onOk={() => form.submit()}>
      {(mutation.error || validation) && <Alert type="error" title={validation || mutation.error?.message} />}
      <Form form={form} layout="vertical" onFinish={save}>
        <Form.Item name="project_id" label="项目" rules={[{ required: true }]}>{fixedProjectId === undefined ? <ProjectSelect disabled={uploading} onChange={() => { form.setFieldValue("allocations", []); setInvoiceFile(null); }} /> : <Input readOnly />}</Form.Item>
        <Space align="start" wrap><Form.Item name="invoice_no" label="发票号码" rules={[{ required: true, whitespace: true }]}><Input maxLength={128} /></Form.Item><Form.Item name="issued_on" label="开票日期" rules={[{ required: true }]}><DateInput /></Form.Item></Space>
        <Form.Item name="amount" label="发票金额（CNY）" rules={moneyRules}><Input inputMode="decimal" /></Form.Item>
        <Form.Item label="发票文件" extra="请上传真实发票（PDF 或图片）。">{projectId ? <ControlledFileUpload projectId={projectId} purpose="INVOICE" value={invoiceFileProject === projectId ? invoiceFile : null} disabled={mutation.pending} onPendingChange={setUploading} onDenied={onDenied} onChange={value => { setInvoiceFile(value); setInvoiceFileProject(value == null ? undefined : projectId); }} /> : "请先选择项目"}</Form.Item>
        {canEditField(fieldAccess, "invoice_serial_number") && <Form.Item name="invoice_serial_number" label="发票流水号"><Input maxLength={128} /></Form.Item>}
        {canEditField(fieldAccess, "invoice_type") && <Form.Item name="invoice_type" label="发票类型"><Input maxLength={32} /></Form.Item>}
        {canEditField(fieldAccess, "is_tax_inclusive") && <Form.Item name="is_tax_inclusive" label="是否含税"><Select allowClear options={[{ label: "含税", value: true }, { label: "不含税", value: false }]} /></Form.Item>}
        {canEditField(fieldAccess, "quantity") && <Form.Item name="quantity" label="数量" rules={[optionalDecimal]}><Input inputMode="decimal" /></Form.Item>}
        {canEditField(fieldAccess, "unit_price") && <Form.Item name="unit_price" label="单价" rules={[optionalDecimal]}><Input inputMode="decimal" /></Form.Item>}
        {canEditField(fieldAccess, "tax_rate") && <Form.Item name="tax_rate" label="开票税点（%）" rules={[optionalDecimal]}><Input inputMode="decimal" /></Form.Item>}
        <Typography.Paragraph>验收组请从「开票事项」登记整组发票；本入口用于原有单项目批次。预计回款日按客户账期计算。</Typography.Paragraph>
        <Form.List name="allocations" rules={[{ validator: async (_, rows) => { if (!rows?.length) throw new Error("请至少添加一条分配"); } }]}>{(fields, { add, remove }, { errors }) => <>
          {fields.map(field => <div key={field.key} className="cash-allocation">
            <Form.Item name={[field.name, "batch_id"]} label="验收批次" rules={[{ required: true }]}>{projectId ? <SourceSelect onDenied={onDenied} key={projectId} projectId={projectId} receipt={false} /> : <Input disabled placeholder="先选择项目" />}</Form.Item>
            <Space align="start" wrap><Form.Item name={[field.name, "amount"]} label="本次分配金额（CNY）" rules={moneyRules}><Input inputMode="decimal" /></Form.Item><Button onClick={() => remove(field.name)}>移除</Button></Space>
          </div>)}<Form.ErrorList errors={errors} /><Button disabled={!projectId || fields.length >= 100} onClick={() => add()}>添加分配</Button>
        </>}</Form.List>
      </Form>
    </Modal>
  </>;
}

type ReverseProps = { kind: "invoice" | "receipt" | "allocation"; id: number; version: number; allowed?: boolean; onChanged: () => void; onDenied: (error: Error) => void };
export function ReverseButton(props: ReverseProps) { return props.kind === "invoice" ? <InvoiceReverseButton {...props} /> : null; }
function InvoiceReverseButton({ id, version, allowed = true, onChanged, onDenied }: ReverseProps) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<{ reason: string; evidence_url: string }>();
  const mutation = useMutation(error => { setOpen(false); onDenied(error); });
  const saveAuthority = useRef(allowed);
  useLayoutEffect(() => { saveAuthority.current = allowed; return () => { saveAuthority.current = false; }; }, [allowed]);
  if (open && !allowed) setOpen(false);
  if (!allowed) return null;
  return <><Button danger onClick={() => { form.resetFields(); setOpen(true); }}>冲销</Button><Modal title="冲销记录" open={open && allowed} destroyOnHidden confirmLoading={mutation.pending} okText="确认冲销" cancelText="取消" onCancel={() => setOpen(false)} onOk={() => form.submit()}>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}<Form form={form} layout="vertical" onFinish={values => { if (saveAuthority.current) void mutation.run(() => settlementApi.reverseInvoice(id, { version, ...values }), () => { setOpen(false); onChanged(); }); }}>
      <Form.Item name="reason" label="冲销原因" rules={[{ required: true, whitespace: true, message: "请填写冲销原因" }]}><Input.TextArea showCount maxLength={1000} /></Form.Item><Form.Item name="evidence_url" label="冲销凭证链接" rules={[{ required: true }, { type: "url" }]}><Input /></Form.Item>
    </Form></Modal></>;
}
