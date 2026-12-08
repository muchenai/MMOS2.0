import { financeItems } from "../../shared/finance/financeItems";
import { canEditField, editablePayload } from "../../shared/finance/fieldAccess";
import { useCallback, useState } from "react";
import { Alert, Button, Checkbox, Descriptions, Form, Input, Space, Tabs } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import { api, type Capabilities, type Schema } from "./api";
import { hasBusinessAccess } from "./permissions";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { CodeValue } from "../../shared/presentation/DataValue";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { financeReturnTo } from "../../shared/navigation/financeNavigation";
import { usePersistedEntityState } from "../../shared/navigation/usePersistedState";

import { CustomerCompanies } from "./CustomerCompanies";
import { CustomerContacts, CustomerProjects } from "./CustomerContacts";

type Customer = Schema["CustomerOut"];

export function CustomerDetail({ id, capabilities, navigate }: { id: number; capabilities: Capabilities; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.customer(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const onBack = () => navigate(financeReturnTo("/finance/customers"));
  if (!state.data) return <ObjectDetailPage title="客户详情" back={{ label: "返回客户台账", onClick: onBack }}><ResourceState error={state.error} reload={state.reload} /></ObjectDetailPage>;
  return <LoadedCustomer key={id} customer={state.data} capabilities={capabilities} onBack={onBack} reload={state.reload} deny={state.deny} />;
}

const CUSTOMER_DETAIL_TABS = new Set(["details", "companies", "contacts", "projects"]);

function LoadedCustomer({ customer, capabilities, onBack, reload, deny }: { customer: Customer; capabilities: Capabilities; onBack: () => void; reload: () => void; deny: (error: Error) => void }) {
  const [editing, setEditing] = useState(false);
  const [activeTab, setActiveTab] = usePersistedEntityState<string>(
    "detail.customer",
    customer.customer_id,
    "details",
    {
      normalize: (raw, fallback) => (typeof raw === "string" && CUSTOMER_DETAIL_TABS.has(raw) ? raw : fallback),
    },
  );
  const canEdit = hasBusinessAccess(capabilities, "annotation.edit_customer") && ["customer_name", "requires_quotation_signing"].some(key => canEditField(customer.field_access, key));
  if (editing && !canEdit) setEditing(false);
  return <ObjectDetailPage title={customer.customer_name ?? "客户详情"} back={{ label: "返回客户台账", onClick: onBack }} actions={<Space wrap>
    {!editing && canEdit && <Button type="primary" onClick={() => setEditing(true)}>编辑客户信息</Button>}
  </Space>}>
    <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={financeItems(customer.field_access, { code: "customer_code", prefix: "project_prefix", status: "status", name: "customer_name", full: "customer_full_name", tax: "taxpayer_id", project: "invoice_project_name", classification: "tax_classification_code", terms: "payment_terms_days", signing: "requires_quotation_signing" }, [
      { key: "code", label: "客户编码", children: <CodeValue value={customer.customer_code} /> },
      { key: "prefix", label: "项目编号前缀", children: <CodeValue value={customer.project_prefix} /> },
      { key: "created", label: "创建时间", children: formatDateTime(customer.created_at) },
    ])} />
    <Tabs activeKey={activeTab} onChange={setActiveTab} items={[{ key: "details", label: "客户信息", children: <>
    {editing && canEdit ? <CustomerEditor customer={customer} deny={deny} onCancel={() => setEditing(false)} onSaved={() => { setEditing(false); reload(); }} />
      : <Descriptions title="客户信息" bordered column={{ xs: 1, sm: 2 }} items={financeItems(customer.field_access, { code: "customer_code", prefix: "project_prefix", status: "status", name: "customer_name", full: "customer_full_name", tax: "taxpayer_id", invoiceProject: "invoice_project_name", taxCode: "tax_classification_code", terms: "payment_terms_days", signing: "requires_quotation_signing" }, [
        { key: "name", label: "客户名称", children: customer.customer_name },
        { key: "signing", label: "是否需要签单", children: customer.requires_quotation_signing ? "需要签单" : "无需签单" },
      ])} />}
    </> }, { key: "companies", label: "公司主体", children: <CustomerCompanies customerId={customer.customer_id} capabilities={capabilities} /> }, { key: "contacts", label: "客户联系人", children: <CustomerContacts customerId={customer.customer_id} customerName={customer.customer_name ?? ""} /> }, { key: "projects", label: "关联项目", children: <CustomerProjects customerId={customer.customer_id} /> }]} />
  </ObjectDetailPage>;
}

function CustomerEditor({ customer, deny, onSaved, onCancel }: { customer: Customer; deny: (error: Error) => void; onSaved: () => void; onCancel: () => void }) {
  const mutation = useMutation(deny);
  const [form] = Form.useForm<Schema["CustomerInput"]>();
  return <Form form={form} layout="vertical" preserve={false} disabled={mutation.pending} initialValues={editablePayload(customer.field_access, customer)} style={{ maxWidth: 760, marginTop: 24 }} onFinish={(values: Schema["CustomerInput"]) => {
    const changed = Object.fromEntries(Object.entries(values).filter(([key]) => form.isFieldTouched(key as keyof Schema["CustomerInput"])));
    void mutation.run(() => api.updateCustomer(customer.customer_id, { ...editablePayload(customer.field_access, changed), version: customer.version }), onSaved);
  }}>
    {canEditField(customer.field_access, "customer_name") && <Form.Item name="customer_name" label="客户名称" extra="用于客户列表和项目选择。" rules={[{ required: true, whitespace: true, message: "请填写客户名称" }, { max: 200 }]}><Input maxLength={200} /></Form.Item>}
    {canEditField(customer.field_access, "requires_quotation_signing") && <Form.Item name="requires_quotation_signing" valuePropName="checked"><Checkbox>是否需要签单</Checkbox></Form.Item>}
    {mutation.error && <Alert type="error" title={mutation.error.message} showIcon />}
    <Space><Button type="primary" htmlType="submit" loading={mutation.pending}>保存客户信息</Button><Button onClick={onCancel}>取消编辑</Button></Space>
  </Form>;
}
