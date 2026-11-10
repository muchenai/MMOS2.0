import { financeItems } from "../../shared/finance/financeItems";
import { canEditField, editablePayload } from "../../shared/finance/fieldAccess";
import { useCallback, useState } from "react";
import { Alert, Button, Checkbox, Descriptions, Form, Input, InputNumber, Popconfirm, Select, Space, Tabs } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import { api, type Capabilities, type Schema } from "./api";
import { hasBusinessAccess } from "./permissions";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { CodeValue } from "../../shared/presentation/DataValue";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { financeReturnTo } from "../../shared/navigation/financeNavigation";

import { customerContactsApi } from "./customerContactsApi";
import { CustomerContacts, CustomerProjects } from "./CustomerContacts";

type Customer = Schema["CustomerOut"];

export function CustomerDetail({ id, capabilities, navigate }: { id: number; capabilities: Capabilities; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.customer(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const onBack = () => navigate(financeReturnTo("/finance/customers"));
  if (!state.data) return <ObjectDetailPage title="客户详情" back={{ label: "返回客户台账", onClick: onBack }}><ResourceState error={state.error} reload={state.reload} /></ObjectDetailPage>;
  return <LoadedCustomer key={id} customer={state.data} capabilities={capabilities} onBack={onBack} reload={state.reload} deny={state.deny} />;
}

function LoadedCustomer({ customer, capabilities, onBack, reload, deny }: { customer: Customer; capabilities: Capabilities; onBack: () => void; reload: () => void; deny: (error: Error) => void }) {
  const [editing, setEditing] = useState(false);
  const canEdit = hasBusinessAccess(capabilities, "annotation.edit_customer") && Object.keys(customer.field_access ?? {}).some(key => canEditField(customer.field_access, key));
  const canSetStatus = hasBusinessAccess(capabilities, "annotation.set_customer_status") && canEditField(customer.field_access, "status");
  if (editing && !canEdit) setEditing(false);
  const retry = useMutation(deny);
  const statusMutation = useMutation(deny);
  return <ObjectDetailPage title={customer.customer_name ?? "客户详情"} description="客户基础资料与结算信息。" back={{ label: "返回客户台账", onClick: onBack }} actions={<Space wrap>
    {!editing && canEdit && <Button type="primary" onClick={() => setEditing(true)}>编辑客户信息</Button>}
    {!canEdit && canSetStatus && customer.status === "ACTIVE" && <Popconfirm title="确认停用此客户？" okText="确认停用" onConfirm={() => void statusMutation.run(() => api.updateCustomer(customer.customer_id, { status: "INACTIVE", version: customer.version }), reload)}><Button loading={statusMutation.pending}>停用客户</Button></Popconfirm>}
  </Space>}>
    <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={financeItems(customer.field_access, { code: "customer_code", prefix: "project_prefix", status: "status", name: "customer_name", full: "customer_full_name", tax: "taxpayer_id", project: "invoice_project_name", classification: "tax_classification_code", terms: "payment_terms_days", signing: "requires_quotation_signing" }, [
      { key: "code", label: "客户编码", children: <CodeValue value={customer.customer_code} /> },
      { key: "prefix", label: "项目编号前缀", children: <CodeValue value={customer.project_prefix} /> },
      { key: "status", label: "状态", children: <EnumTag domain="customer" value={customer.status} /> },
      { key: "created", label: "创建时间", children: formatDateTime(customer.created_at) },
    ])} />
    {customer.sync_status && customer.sync_status !== "COMPLETE" && <Alert type={customer.sync_status === "FAILED" ? "warning" : "info"} showIcon title={customer.sync_status === "FAILED" ? "客户资料已保存，部分财务资料同步失败" : "客户资料同步处理中"} description={customer.sync_error || "后续财务资料将在同步完成后更新。"} action={canEdit && <Button loading={retry.pending} onClick={() => void retry.run(() => customerContactsApi.retryFinanceSync(customer.customer_id), reload)}>重试财务同步</Button>} />}
    {retry.error && <Alert type="error" title={retry.error.message} />}
    {statusMutation.error && <Alert type="error" title={statusMutation.error.message} />}
    <Tabs destroyOnHidden items={[{ key: "details", label: "客户信息", children: <>
    {editing && canEdit ? <CustomerEditor customer={customer} canSetStatus={canSetStatus} deny={deny} onCancel={() => setEditing(false)} onSaved={() => { setEditing(false); reload(); }} />
      : <Descriptions title="客户信息" bordered column={{ xs: 1, sm: 2 }} items={financeItems(customer.field_access, { code: "customer_code", prefix: "project_prefix", status: "status", name: "customer_name", full: "customer_full_name", tax: "taxpayer_id", invoiceProject: "invoice_project_name", taxCode: "tax_classification_code", terms: "payment_terms_days", signing: "requires_quotation_signing" }, [
        { key: "name", label: "客户名称", children: customer.customer_name },
        { key: "full", label: "客户全称", children: customer.customer_full_name || "未填写" },
        { key: "tax", label: "纳税人识别号", children: customer.taxpayer_id || "未填写" },
        { key: "invoiceProject", label: "项目名称（开票）", children: customer.invoice_project_name || "待补充" },
        { key: "taxCode", label: "产品和服务编码", children: <CodeValue value={customer.tax_classification_code || "待补充"} /> },
        { key: "terms", label: "账期（天）", children: customer.payment_terms_days == null ? "未设置" : `${customer.payment_terms_days} 天` },
        { key: "signing", label: "是否需要签单", children: customer.requires_quotation_signing ? "需要签单" : "无需签单" },
      ])} />}
    </> }, { key: "contacts", label: "客户联系人", children: <CustomerContacts customerId={customer.customer_id} customerName={customer.customer_name ?? ""} /> }, { key: "projects", label: "关联项目", children: <CustomerProjects customerId={customer.customer_id} /> }]} />
  </ObjectDetailPage>;
}

function CustomerEditor({ customer, canSetStatus, deny, onSaved, onCancel }: { customer: Customer; canSetStatus: boolean; deny: (error: Error) => void; onSaved: () => void; onCancel: () => void }) {
  const mutation = useMutation(deny);
  const [form] = Form.useForm<Schema["CustomerInput"]>();
  return <Form form={form} layout="vertical" preserve={false} disabled={mutation.pending} initialValues={editablePayload(customer.field_access, customer)} style={{ maxWidth: 760, marginTop: 24 }} onFinish={(values: Schema["CustomerInput"]) => {
    const changed = Object.fromEntries(Object.entries(values).filter(([key]) => form.isFieldTouched(key as keyof Schema["CustomerInput"])));
    void mutation.run(() => api.updateCustomer(customer.customer_id, { ...editablePayload(customer.field_access, changed), version: customer.version }), onSaved);
  }}>
    {canEditField(customer.field_access, "customer_name") && <Form.Item name="customer_name" label="客户名称" extra="用于客户列表和项目选择。" rules={[{ required: true, whitespace: true, message: "请填写客户名称" }, { max: 200 }]}><Input maxLength={200} /></Form.Item>}
    {canEditField(customer.field_access, "customer_full_name") && <Form.Item name="customer_full_name" label="客户全称" extra="开票时作为购买方名称。" rules={[{ required: true, whitespace: true }, { max: 200 }]}><Input maxLength={200} placeholder="填写客户完整名称" /></Form.Item>}
    {canEditField(customer.field_access, "taxpayer_id") && <Form.Item name="taxpayer_id" label="纳税人识别号" rules={[{ required: true, whitespace: true }, { max: 64 }]}><Input maxLength={64} placeholder="填写纳税人识别号" /></Form.Item>}
    {canEditField(customer.field_access, "invoice_project_name") && <Form.Item name="invoice_project_name" label="项目名称（开票）" extra="用于开票项目名称；留空时开票业务显示待补充。" rules={[{ max: 200 }]}><Input maxLength={200} placeholder="选填" /></Form.Item>}
    {canEditField(customer.field_access, "tax_classification_code") && <Form.Item name="tax_classification_code" label="产品和服务编码" extra="商品和服务税收编码，按文本保存。" rules={[{ max: 64 }]}><Input maxLength={64} placeholder="选填" /></Form.Item>}
    {canEditField(customer.field_access, "payment_terms_days") && <Form.Item name="payment_terms_days" label="账期（天）" extra="留空表示未设置；填写 0 表示 0 天账期。" rules={[{ validator: (_, value: unknown) => value == null || typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= 2147483647 ? Promise.resolve() : Promise.reject(new Error("账期请输入非负整数（天）")) }]}><InputNumber min={0} max={2147483647} style={{ width: "100%" }} placeholder="例如 30" /></Form.Item>}
    {canSetStatus && <Form.Item name="status" label="状态" rules={[{ required: true }]}><Select options={customer.status === "INACTIVE" ? [{ value: "INACTIVE", label: "停用" }] : [{ value: "ACTIVE", label: "启用" }, { value: "INACTIVE", label: "停用" }]} /></Form.Item>}
    {canEditField(customer.field_access, "requires_quotation_signing") && <Form.Item name="requires_quotation_signing" valuePropName="checked"><Checkbox>是否需要签单</Checkbox></Form.Item>}
    {mutation.error && <Alert type="error" title={mutation.error.message} showIcon />}
    <Space><Button type="primary" htmlType="submit" loading={mutation.pending}>保存客户信息</Button><Button onClick={onCancel}>取消编辑</Button></Space>
  </Form>;
}
