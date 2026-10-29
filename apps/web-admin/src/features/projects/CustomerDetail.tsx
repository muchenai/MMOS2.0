import { useCallback, useState } from "react";
import { Alert, App, Button, Checkbox, Descriptions, Form, Input, InputNumber, Select, Space } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { CodeValue } from "../../shared/presentation/DataValue";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { financeReturnTo } from "../../shared/navigation/financeNavigation";

type Customer = Schema["CustomerOut"];

export function CustomerDetail({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.customer(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const onBack = () => navigate(financeReturnTo("/finance/customers"));
  if (!state.data) return <ObjectDetailPage title="客户详情" back={{ label: "返回客户台账", onClick: onBack }}><ResourceState error={state.error} reload={state.reload} /></ObjectDetailPage>;
  return <LoadedCustomer key={id} customer={state.data} onBack={onBack} reload={state.reload} deny={state.deny} />;
}

function LoadedCustomer({ customer, onBack, reload, deny }: { customer: Customer; onBack: () => void; reload: () => void; deny: (error: Error) => void }) {
  const [editing, setEditing] = useState(false);
  const { message } = App.useApp();
  return <ObjectDetailPage title={customer.customer_name} description="维护客户基础资料与结算信息。" back={{ label: "返回客户台账", onClick: onBack }} actions={<Space wrap>
    {!editing && <Button type="primary" onClick={() => setEditing(true)}>编辑客户信息</Button>}
  </Space>}>
    <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: "code", label: "客户编码", children: <CodeValue value={customer.customer_code} /> },
      { key: "prefix", label: "项目编号前缀", children: <CodeValue value={customer.project_prefix} /> },
      { key: "status", label: "状态", children: <EnumTag domain="customer" value={customer.status} /> },
    ]} />
    {editing ? <CustomerEditor customer={customer} deny={deny} onCancel={() => setEditing(false)} onSaved={() => { setEditing(false); void message.success("客户信息已保存"); reload(); }} />
      : <Descriptions title="客户信息" bordered column={{ xs: 1, sm: 2 }} items={[
        { key: "name", label: "客户名称", children: customer.customer_name },
        { key: "full", label: "客户全称", children: customer.customer_full_name || "未填写" },
        { key: "tax", label: "纳税人识别号", children: customer.taxpayer_id || "未填写" },
        { key: "contact", label: "对接人", children: customer.contact_name || "待补充" },
        { key: "invoiceProject", label: "项目名称（开票）", children: customer.invoice_project_name || "待补充" },
        { key: "taxCode", label: "产品和服务编码", children: <CodeValue value={customer.tax_classification_code || "待补充"} /> },
        { key: "terms", label: "账期（天）", children: customer.payment_terms_days == null ? "未设置" : `${customer.payment_terms_days} 天` },
        { key: "signing", label: "报价签单确认", children: customer.requires_quotation_signing ? "报价通过前必须完成签单确认" : "不要求签单确认" },
      ]} />}
  </ObjectDetailPage>;
}

function CustomerEditor({ customer, deny, onSaved, onCancel }: { customer: Customer; deny: (error: Error) => void; onSaved: () => void; onCancel: () => void }) {
  const mutation = useMutation(deny);
  return <Form layout="vertical" disabled={mutation.pending} initialValues={customer} style={{ maxWidth: 760, marginTop: 24 }} onFinish={(values: Schema["CustomerInput"]) => void mutation.run(() => api.updateCustomer(customer.customer_id, {
    customer_name: values.customer_name.trim(),
    customer_full_name: values.customer_full_name?.trim() ?? "",
    taxpayer_id: values.taxpayer_id?.trim() ?? "",
    contact_name: values.contact_name?.trim() ?? "",
    invoice_project_name: values.invoice_project_name?.trim() ?? "",
    tax_classification_code: values.tax_classification_code?.trim() ?? "",
    payment_terms_days: values.payment_terms_days ?? null,
    status: values.status,
    requires_quotation_signing: values.requires_quotation_signing,
    version: customer.version,
  }), onSaved)}>
    <Form.Item name="customer_name" label="客户名称" extra="用于客户列表和项目选择。" rules={[{ required: true, whitespace: true, message: "请填写客户名称" }, { max: 200 }]}><Input maxLength={200} /></Form.Item>
    <Form.Item name="customer_full_name" label="客户全称" extra="开票时作为购买方名称。" rules={[{ required: true, whitespace: true }, { max: 200 }]}><Input maxLength={200} placeholder="填写客户完整名称" /></Form.Item>
    <Form.Item name="taxpayer_id" label="纳税人识别号" rules={[{ required: true, whitespace: true }, { max: 64 }]}><Input maxLength={64} placeholder="填写纳税人识别号" /></Form.Item>
    <Form.Item name="contact_name" label="对接人" extra="有值时保存；缺失不阻断客户保存。" rules={[{ max: 100 }]}><Input maxLength={100} placeholder="选填" /></Form.Item>
    <Form.Item name="invoice_project_name" label="项目名称（开票）" extra="用于开票项目名称；留空时开票业务显示待补充。" rules={[{ max: 200 }]}><Input maxLength={200} placeholder="选填" /></Form.Item>
    <Form.Item name="tax_classification_code" label="产品和服务编码" extra="商品和服务税收编码，按文本保存。" rules={[{ max: 64 }]}><Input maxLength={64} placeholder="选填" /></Form.Item>
    <Form.Item name="payment_terms_days" label="账期（天）" extra="留空表示未设置；填写 0 表示 0 天账期。" rules={[{ validator: (_, value: unknown) => value == null || typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= 2147483647 ? Promise.resolve() : Promise.reject(new Error("账期请输入非负整数（天）")) }]}><InputNumber min={0} max={2147483647} style={{ width: "100%" }} placeholder="例如 30" /></Form.Item>
    <Form.Item name="status" label="状态" rules={[{ required: true }]}><Select options={[{ value: "ACTIVE", label: "启用" }, { value: "INACTIVE", label: "停用" }]} /></Form.Item>
    <Form.Item name="requires_quotation_signing" valuePropName="checked"><Checkbox>报价通过前必须完成签单确认</Checkbox></Form.Item>
    {mutation.error && <Alert type="error" title={mutation.error.message} showIcon />}
    <Space><Button type="primary" htmlType="submit" loading={mutation.pending}>保存客户信息</Button><Button onClick={onCancel}>取消编辑</Button></Space>
  </Form>;
}
