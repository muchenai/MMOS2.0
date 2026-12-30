import { useCallback, useRef, useState } from "react";
import { Alert, App, Button, Descriptions, Form, Input, InputNumber, Modal, Popconfirm, Space, Table, Tabs, Tag } from "antd";
import type { Capabilities, Schema } from "./api";
import { customerCompaniesApi } from "./customerCompaniesApi";
import { customerContactsApi } from "./customerContactsApi";
import { canEditField, canReadField, editablePayload, financeAllowed, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { hasBusinessAccess } from "./permissions";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { RemoteSelect } from "./RemoteSelect";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useClampPage } from "../../shared/navigation/usePersistedState";
import { CustomerContacts, CustomerProjects } from "./CustomerContacts";
import { customerVisitTabs } from "./customerVisitTabs";

type Company = Schema["CustomerCompanyOut"];
type Basic = Schema["CustomerCompanyBasic"];
const fields = [
  { key: "short_name", label: "主体简称", required: true, max: 200, placeholder: "请输入主体简称，如某某科技" },
  { key: "full_name", label: "公司全称", required: true, max: 200, placeholder: "请输入营业执照上的公司全称" },
  { key: "taxpayer_id", label: "纳税人识别号", required: true, max: 32, placeholder: "请输入 6–32 位纳税人识别号" },
  { key: "invoice_project_name", label: "项目名称（开票）", max: 200, placeholder: "选填，请输入开票项目名称" },
  { key: "tax_classification_code", label: "产品和服务编码", max: 64, placeholder: "选填，请输入产品和服务编码" },
] as const;

function companyAccess(access?: FieldAccessMap): FieldAccessMap {
  return Object.fromEntries(Object.entries({
    ...access, short_name: access?.customer_name, full_name: access?.customer_full_name,
    company_code: access?.customer_code,
  }).filter((entry): entry is [string, NonNullable<typeof entry[1]>] => !!entry[1]));
}

export function CustomerCompanies({ customerId, capabilities }: { customerId: number; capabilities?: Capabilities }) {
  const complete = !!capabilities && hasBusinessAccess(capabilities, "annotation.view_customers");
  const allowed = (operation: string) => !!capabilities && hasBusinessAccess(capabilities, `annotation.${operation}`);
  const newCompanyAccess = companyAccess(capabilities?.finance_fields?.customer);
  const canCreate = complete && allowed("create_customer") &&
    fields.every(field => !("required" in field) || canEditField(newCompanyAccess, field.key));
  const canEdit = (company: Company) => allowed("edit_customer") &&
    (fields.some(field => canEditField(company.field_access, field.key)) || canEditField(company.field_access, "payment_terms_days"));
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Company | "new">();
  const [selectedId, setSelected] = useState<number>();
  const state = useResource(useCallback(async (signal: AbortSignal): Promise<{ count: number; items: (Company | Basic)[] }> => complete
    ? customerCompaniesApi.list(customerId, { search, offset: (page - 1) * 20, limit: 20 }, signal)
    : customerCompaniesApi.options(customerId, { search, offset: (page - 1) * 20, limit: 20 }, signal), [complete, customerId, search, page]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  const data = state.data;
  useClampPage(data?.count, page, 20, setPage);
  const selectedRow = data?.items.find(row => row.company_id === selectedId);
  const selected = selectedRow && "version" in selectedRow ? selectedRow : undefined;
  const editingRow = editing && editing !== "new" ? data?.items.find(row => row.company_id === editing.company_id) : undefined;
  const currentEditing = editingRow && "version" in editingRow ? editingRow : undefined;
  const saveComplete = () => { setEditing(undefined); setSelected(undefined); state.reload(); };
  return <>
    <Space wrap style={{ marginBottom: 16 }}>
      <ControlledSearchInput
        aria-label="搜索公司主体"
        placeholder={complete ? "搜索主体编号、简称、全称或税号" : "搜索主体编号、简称或全称"}
        value={search}
        onSearch={value => { setSearch(value); setPage(1); }}
        style={{ width: 320, maxWidth: "100%" }}
      />
      {search && <Button onClick={() => { setSearch(""); setPage(1); }}>清除条件</Button>}
      {canCreate && <Button type="primary" onClick={() => setEditing("new")}>新增公司主体</Button>}
    </Space>
    {!data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<Company | Basic>
      rowKey="company_id" dataSource={data.items} scroll={{ x: 760 }} pagination={{ current: page, pageSize: 20, total: data.count, showSizeChanger: false, onChange: setPage }}
      columns={[
        { title: "主体编号", dataIndex: "company_code", width: 140 },
        { title: "主体简称", dataIndex: "short_name", width: 160 },
        { title: "公司全称", dataIndex: "full_name", render: (value, row) => <Space orientation="vertical" size={0}><span>{value ?? "无权限"}</span>{"sync_status" in row && row.sync_status === "FAILED" && <Tag color="warning">财务资料待同步</Tag>}</Space> },
        { title: "状态", dataIndex: "status", width: 100, render: value => value == null ? "无权限" : <Tag color={value === "ACTIVE" ? "green" : "default"}>{value === "ACTIVE" ? "启用" : "已停用"}</Tag> },
        ...(complete ? [{ title: "操作", width: 290, render: (_: unknown, row: Company | Basic) => "version" in row && <Space wrap>
          <Button type="link" onClick={() => setSelected(row.company_id)}>详情</Button>
          {canEdit(row) && <Button type="link" onClick={() => setEditing(row)}>编辑</Button>}
          {allowed("set_customer_status") && canEditField(row.field_access, "status") && row.status === "ACTIVE" && <Popconfirm title="停用此公司主体？" description="停用后不能用于新开票，已有业务和历史记录保留。" onConfirm={() => mutation.run(() => customerCompaniesApi.update(row.company_id, { version: row.version, status: "INACTIVE" }), saveComplete)}><Button type="link" disabled={mutation.pending}>停用</Button></Popconfirm>}
          {allowed("delete_customer") && <Popconfirm title={`删除 ${row.short_name ?? "该主体"}（${row.company_code ?? row.company_id}）？`} description={row.full_name ?? "存在业务或历史引用时不能删除。"} onConfirm={() => mutation.run(() => customerCompaniesApi.remove(row.company_id, row.version), saveComplete)}><Button type="link" danger disabled={mutation.pending}>删除</Button></Popconfirm>}
        </Space> }] : []),
      ]} />}
    {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
    {editing && data && (editing === "new" ? canCreate : currentEditing && canEdit(currentEditing)) && <CompanyEditor key={editing === "new" ? "new" : `${currentEditing?.company_id}:${JSON.stringify(currentEditing?.field_access)}`} customerId={customerId} company={currentEditing} access={editing === "new" ? newCompanyAccess : currentEditing!.field_access} onSaved={saveComplete} onCancel={() => setEditing(undefined)} onDenied={state.deny} />}
    <Modal title="公司主体详情" open={!!selected && !!data} onCancel={() => setSelected(undefined)} footer={null} width={760} destroyOnHidden>
      {selected && <>
        {selected.sync_status && selected.sync_status !== "COMPLETE" && <Alert style={{ marginBottom: 12 }} showIcon type={selected.sync_status === "FAILED" ? "warning" : "info"} title={selected.sync_status === "FAILED" ? "主体资料已保存，财务同步未完成" : "财务资料同步中"} description={selected.sync_error || undefined} action={financeAllowed(capabilities) && selected.can_retry_sync && <Button loading={mutation.pending} onClick={() => void mutation.run(() => customerCompaniesApi.retrySync(selected.company_id), state.reload)}>重试主体财务同步</Button>} />}
        {(selected.warnings ?? []).map(warning => <Alert key={warning} type="warning" title={warning} style={{ marginBottom: 12 }} />)}
        <Tabs destroyOnHidden items={[{ key: "details", label: "主体资料", children: <Descriptions bordered column={{ xs: 1, sm: 2 }} items={[
          { key: "code", label: "主体编号", children: selected.company_code ?? "无权限" },
          { key: "customer", label: "所属客户", children: selected.customer_name ?? "无权限" },
          ...fields.map(field => ({ key: field.key, label: field.label, children: canReadField(selected.field_access, field.key) ? selected[field.key] || "待补充" : "无权限" })),
          { key: "terms", label: "账期", children: !canReadField(selected.field_access, "payment_terms_days") ? "无权限" : selected.payment_terms_days == null ? "待补充" : `${selected.payment_terms_days} 天` },
          { key: "created", label: "入库时间", children: formatDateTime(selected.created_at) },
        ]} /> }, { key: "contacts", label: "联系人", children: <CustomerContacts customerId={selected.customer_id} customerName={selected.customer_name ?? ""} companyId={selected.company_id} /> },
          ...customerVisitTabs(capabilities, selected.customer_id, selected.company_id),
          { key: "projects", label: "关联项目", children: <CustomerProjects customerId={selected.customer_id} companyId={selected.company_id} /> }]} />
      </>}
    </Modal>
  </>;
}

function CompanyEditor({ customerId, company, access, onSaved, onCancel, onDenied }: { customerId: number; company?: Company; access: FieldAccessMap; onSaved: () => void; onCancel: () => void; onDenied: (error: Error) => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm<Schema["CustomerCompanyCreate"]>();
  const mutation = useMutation(onDenied);
  const request = useRef<{ content: string; key: string } | null>(null);
  const trimStrings = <T extends Record<string, unknown>>(obj: T): T =>
    Object.fromEntries(
      Object.entries(obj).map(([key, value]) => [key, typeof value === "string" ? value.trim() : value]),
    ) as T;
  const save = (values: Schema["CustomerCompanyCreate"]) => {
    if (company) {
      const changed = trimStrings(Object.fromEntries(Object.entries(values).filter(([key]) => form.isFieldTouched(key as keyof Schema["CustomerCompanyCreate"]))));
      const fieldsToSave = editablePayload(access, changed);
      if (form.isFieldTouched("customer_id")) fieldsToSave.customer_id = values.customer_id;
      const effective = Object.fromEntries(
        Object.entries(fieldsToSave).filter(([key, value]) => {
          const current = company[key as keyof Company];
          return (typeof current === "string" ? current.trim() : current) !== value;
        }),
      );
      if (Object.keys(effective).length === 0) {
        message.info("未修改任何内容");
        onCancel();
        return;
      }
      void mutation.run(() => customerCompaniesApi.update(company.company_id, { ...effective, version: company.version }), onSaved);
      return;
    }
    void mutation.run(async () => {
      const cleaned = trimStrings(values);
      const content = JSON.stringify(cleaned);
      if (request.current?.content !== content) request.current = { content, key: createIdempotencyKey() };
      return customerCompaniesApi.create({ ...cleaned, customer_id: customerId, idempotency_key: request.current.key });
    }, onSaved);
  };
  return <Modal title={company ? "编辑公司主体" : "新增公司主体"} open onCancel={() => { if (!mutation.pending) onCancel(); }} footer={null} mask={{ closable: false }} destroyOnHidden width={680}>
    <Form form={form} layout="vertical" disabled={mutation.pending} initialValues={company ? { ...editablePayload(access, company), customer_id: company.customer_id } : { customer_id: customerId }} onFinish={save}>
      {company && canEditField(access, "short_name") && <Form.Item name="customer_id" label="所属客户" rules={[{ required: true }]} extra="有业务或历史引用的主体不能变更所属客户。"><RemoteSelect kind="customers" loadOptions={customerContactsApi.customerOptions} initialLabel={company.customer_name ?? "当前客户"} /></Form.Item>}
      {fields.filter(field => canEditField(access, field.key)).map(field => <Form.Item key={field.key} name={field.key} label={field.label} validateFirst rules={[
        { required: "required" in field && field.required, whitespace: true, message: `请填写${field.label}` },
        { max: field.max },
        ...(field.key === "taxpayer_id" ? [{
          validator: (_: unknown, value: unknown) => {
            const text = value == null ? "" : String(value).trim();
            if (!text) return Promise.resolve();
            return /^[0-9A-Za-z-]{6,32}$/.test(text)
              ? Promise.resolve()
              : Promise.reject(new Error("纳税人识别号仅支持 6–32 位字母、数字或连字符"));
          },
        }] : []),
      ]}><Input maxLength={field.max} placeholder={field.placeholder} /></Form.Item>)}
      {canEditField(access, "payment_terms_days") && <Form.Item name="payment_terms_days" label="账期（天）" rules={[{ type: "number", min: 0, max: 3650, message: "账期须为 0–3650 天的整数" }]}><InputNumber min={0} max={3650} precision={0} placeholder="选填（0–3650）" style={{ width: "100%" }} /></Form.Item>}
      {mutation.error && <Alert type="error" title={mutation.error.message} showIcon style={{ marginBottom: 16 }} />}
      <div className="customer-modal-actions">
        <Button disabled={mutation.pending} onClick={onCancel}>取消</Button>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>保存主体</Button>
      </div>
    </Form>
  </Modal>;
}
