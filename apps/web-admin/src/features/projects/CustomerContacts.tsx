import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Space, Table, Tabs, Tag } from "antd";
import type { Schema } from "./api";
import { customerContactsApi } from "./customerContactsApi";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { RemoteSelect } from "./RemoteSelect";
import { CompanySelect } from "./CompanySelect";
import { CustomerVisits } from "./CustomerVisits";
import { ProjectCustomerInformation } from "./ProjectCustomerInformation";
import { ProjectCompanyEditor } from "./ProjectCompanyEditor";
import {
  contactNames,
  customerContactRoles,
  customerTypeLabel,
  companyLabel,
} from "./customerContactDefinitions";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useClampPage } from "../../shared/navigation/usePersistedState";

type Contact = Schema["CustomerContactOut"];
export function CustomerContacts({
  customerId,
  customerName,
  companyId,
}: {
  customerId: number;
  customerName: string;
  companyId?: number;
}) {
  const authority = useResource(customerContactsApi.capabilities, {
    refreshOnPermissionsChanged: true,
  });
  if (!authority.data)
    return <ResourceState error={authority.error} reload={authority.reload} />;
  return (
    <ContactList
      key={JSON.stringify(authority.data)}
      customerId={customerId}
      customerName={customerName}
      companyId={companyId}
      capabilities={authority.data}
    />
  );
}
function ContactList({
  customerId,
  customerName,
  companyId,
  capabilities,
}: {
  customerId: number;
  customerName: string;
  companyId?: number;
  capabilities: Schema["CustomerContactCapabilities"];
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Contact | "new">();
  const [savingContact, setSavingContact] = useState(false);
  const [selected, setSelected] = useState<Contact>();
  const [companyFilter, setCompanyFilter] = useState<number>();
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.list(
          customerId,
          { search, company_id: companyId ?? companyFilter, offset: (page - 1) * 20, limit: 20 },
          signal,
        ),
      [customerId, companyId, companyFilter, search, page],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  useClampPage(state.data?.count, page, 20, setPage);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const hasFilter = Boolean(search || (!companyId && companyFilter !== undefined));
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Space wrap style={{ width: "100%" }}>
        {!companyId && <div style={{ width: 300, maxWidth: "100%" }}><CompanySelect customerId={customerId} value={companyFilter} placeholder="按公司主体筛选" onChange={value => { setCompanyFilter(value); setPage(1); }} /></div>}
        <ControlledSearchInput
          aria-label="搜索客户联系人"
          placeholder="按姓名搜索联系人"
          value={search}
          onSearch={(value) => {
            setSearch(value);
            setPage(1);
          }}
        />
        {hasFilter && (
          <Button onClick={() => { setSearch(""); setCompanyFilter(undefined); setPage(1); }}>
            清除条件
          </Button>
        )}
        {capabilities.can_manage && (
          <Button type="primary" onClick={() => setEditing("new")}>
            新增联系人
          </Button>
        )}
      </Space>
      <Table<Contact>
        rowKey="id"
        loading={state.loading}
        scroll={{ x: 780 }}
        dataSource={state.data.items}
        pagination={{
          current: page,
          pageSize: 20,
          total: state.data.count,
          showSizeChanger: false,
          onChange: setPage,
        }}
        columns={[
          {
            title: "姓名",
            dataIndex: "name",
            render: (name: string, row: Contact) => (
              <Button type="link" onClick={() => setSelected(row)}>
                {name}
              </Button>
            ),
          },
          {
            title: "关联项目",
            dataIndex: "project_count",
            render: (value?: number) => value ?? 0,
          },
          { title: "公司主体", render: (_: unknown, row: Contact) => companyLabel(row.company_snapshot) },
          {
            title: "承担的项目角色",
            dataIndex: "project_roles",
            render: (roles: string[] = []) => roles.length ? (
              <Space size={[4, 4]} wrap>
                {roles.map((role) => (
                  <Tag
                    key={role}
                    color={role === "customer_poc" ? "blue" : role === "customer_pm" ? "purple" : "cyan"}
                  >
                    {customerContactRoles.find((item) => item.role === role)?.label ?? role}
                  </Tag>
                ))}
              </Space>
            ) : "未填写",
          },
          ...(capabilities.can_view_visits ? [{
            title: "最近拜访日期",
            dataIndex: "last_visit_date",
            render: (value: string | null, row: Contact) =>
              row.can_view_visits ? (value ?? "暂无拜访记录") : "—",
          }] : []),
          {
            title: "操作",
            render: (_, row) => (
              <Space>
                <Button type="link" onClick={() => setSelected(row)}>详情</Button>
                {row.can_edit && capabilities.can_manage && (
                  <Button type="link" onClick={() => setEditing(row)}>编辑联系人</Button>
                )}
              </Space>
            ),
          },
        ]}
      />
      <Modal
        title={editing === "new" ? "新增联系人" : "编辑联系人"}
        open={Boolean(editing)}
        destroyOnHidden
        footer={null}
        closable={!savingContact}
        keyboard={!savingContact}
        mask={{ closable: !savingContact }}
        onCancel={() => { if (!savingContact) setEditing(undefined); }}
      >
        {editing && (
          <ContactEditor
            contact={editing === "new" ? undefined : editing}
            customerId={customerId}
            companyId={companyId}
            customerName={customerName}
            onCancel={() => setEditing(undefined)}
            onPendingChange={setSavingContact}
            onDenied={state.deny}
            onSaved={() => {
              setEditing(undefined);
              state.reload();
            }}
          />
        )}
      </Modal>
      <Modal
        title={selected?.name ?? "联系人详情"}
        open={Boolean(selected)}
        destroyOnHidden
        footer={null}
        width={1000}
        onCancel={() => setSelected(undefined)}
      >
        {selected && (
          <Tabs
            destroyOnHidden
            items={[
              {
                key: "projects",
                label: "关联项目",
                children: (
                  <ContactProjects
                    contactId={selected.id}
                    customerId={customerId}
                    onChanged={state.reload}
                  />
                ),
              },
              ...(selected.can_view_visits && capabilities.can_view_visits
                ? [
                    {
                      key: "visits",
                      label: "拜访记录",
                      children: (
                        <CustomerVisits
                          contactId={selected.id}
                          canManage={capabilities.can_manage_visits}
                          onChanged={state.reload}
                        />
                      ),
                    },
                  ]
                : []),
            ]}
          />
        )}
      </Modal>
    </Space>
  );
}
function ContactEditor({
  contact,
  customerId,
  companyId,
  customerName,
  onCancel,
  onPendingChange,
  onDenied,
  onSaved,
}: {
  contact?: Contact;
  customerId: number;
  companyId?: number;
  customerName: string;
  onCancel: () => void;
  onPendingChange: (pending: boolean) => void;
  onDenied: (error: Error) => void;
  onSaved: () => void;
}) {
  const mutation = useMutation(onDenied);
  useEffect(() => {
    onPendingChange(mutation.pending);
    return () => onPendingChange(false);
  }, [mutation.pending, onPendingChange]);
  const attempt = useRef<{ content: string; key: string } | null>(null);
  const [form] = Form.useForm();
  const selectedCustomer: unknown = Form.useWatch("customer_id", form);
  return (
    <Form
      form={form}
      layout="vertical"
      initialValues={contact ?? { customer_id: customerId, company_id: companyId }}
      disabled={mutation.pending}
      onFinish={(values: { company_id: number; name: string }) => {
        const fields = {
          company_id: values.company_id,
          name: values.name.trim(),
        };
        const content = JSON.stringify(fields);
        if (attempt.current?.content !== content)
          attempt.current = { content, key: createIdempotencyKey() };
        const idempotency_key = attempt.current.key;
        void mutation.run(
          () =>
            contact
              ? customerContactsApi.update(contact.id, {
                  ...fields,
                  version: contact.version,
                })
              : customerContactsApi.create({ ...fields, idempotency_key }),
          onSaved,
        );
      }}
    >
      <Form.Item name="customer_id" label="筛选客户" rules={[{ required: true }]}>
        <RemoteSelect
          kind="customers"
          disabled={companyId != null}
          loadOptions={customerContactsApi.customerOptions}
          initialLabel={contact?.customer_name ?? customerName}
          onChange={() => form.setFieldValue("company_id", null)}
        />
      </Form.Item>
      <Form.Item name="company_id" label="所属公司主体" rules={[{ required: true, message: "请选择所属公司主体" }]}>
        <CompanySelect disabled={companyId != null} placeholder="搜索并选择所属公司主体" key={typeof selectedCustomer === "number" ? selectedCustomer : customerId} customerId={typeof selectedCustomer === "number" ? selectedCustomer : customerId} initialLabel={companyLabel(contact?.company_snapshot)} />
      </Form.Item>
      <Form.Item
        name="name"
        label="姓名"
        rules={[
          { required: true, whitespace: true, message: "请填写联系人姓名" },
        ]}
      >
        <Input placeholder="请输入联系人姓名" />
      </Form.Item>
      {mutation.error && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 12 }} />}
      <div className="customer-modal-actions">
        <Button disabled={mutation.pending} onClick={onCancel}>
          取消
        </Button>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>
          保存联系人
        </Button>
      </div>
    </Form>
  );
}
function ContactProjects({
  contactId,
  customerId,
  onChanged,
}: {
  contactId: number;
  customerId: number;
  onChanged: () => void;
}) {
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.projects(contactId, (page - 1) * 20, signal),
      [contactId, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const [selected, setSelected] = useState<number>();
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <>
      <Table
        rowKey="project_id"
        dataSource={state.data.items}
        pagination={{
          current: page,
          pageSize: 20,
          total: state.data.count,
          showSizeChanger: false,
          onChange: setPage,
        }}
        columns={[
          { title: "项目编号", dataIndex: "project_code" },
          { title: "项目名称", dataIndex: "project_name" },
          {
            title: "项目角色",
            dataIndex: "roles",
            render: (roles: string[]) =>
              roles
                .map(
                  (role) =>
                    customerContactRoles.find((field) => field.role === role)
                      ?.label ?? role,
                )
                .join("、"),
          },
          {
            title: "操作",
            render: (_, row) => (
              <Button onClick={() => setSelected(row.project_id)}>
                查看项目客户信息
              </Button>
            ),
          },
        ]}
      />
      <Modal
        title="项目客户信息"
        open={Boolean(selected)}
        destroyOnHidden
        footer={null}
        width={900}
        onCancel={() => setSelected(undefined)}
      >
        {selected && (
          <ProjectCustomerInformation
            projectId={selected}
            customerId={customerId}
            onChanged={() => {
              state.reload();
              onChanged();
            }}
          />
        )}
      </Modal>
    </>
  );
}
export function CustomerProjects({ customerId, companyId }: { customerId: number; companyId?: number }) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number>();
  const [companyProjectId, setCompanyProjectId] = useState<number>();
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.customerProjects(
          customerId,
          { search, company_id: companyId, offset: (page - 1) * 20, limit: 20 },
          signal,
        ),
      [customerId, companyId, search, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useClampPage(state.data?.count, page, 20, setPage);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <>
      <Space wrap style={{ marginBottom: 16 }}>
        <ControlledSearchInput
          aria-label="搜索客户项目"
          placeholder="搜索项目编号或名称"
          value={search}
          onSearch={(value) => {
            setSearch(value);
            setPage(1);
          }}
        />
        {search && (
          <Button onClick={() => { setSearch(""); setPage(1); }}>
            清除条件
          </Button>
        )}
      </Space>
      <Table
        rowKey="project_id"
        dataSource={state.data.items}
        scroll={{ x: 900 }}
        pagination={{
          current: page,
          pageSize: 20,
          total: state.data.count,
          showSizeChanger: false,
          onChange: setPage,
        }}
        columns={[
          { title: "项目编号", dataIndex: "project_code" },
          { title: "项目名称", dataIndex: "project_name" },
          { title: "公司主体", dataIndex: "company_snapshot", render: companyLabel },
          {
            title: "客户类型",
            dataIndex: "customer_type",
            render: customerTypeLabel,
          },
          ...customerContactRoles.map(({ role, label }) => ({
            title: label,
            dataIndex: role,
            render: contactNames,
          })),
          {
            title: "操作",
            render: (_, row) => <Space>
              {row.can_view_information !== false && <Button onClick={() => setSelected(row.project_id)}>查看项目客户信息</Button>}
              {row.can_change_company && <Button onClick={() => setCompanyProjectId(row.project_id)}>补填或更正公司主体</Button>}
            </Space>,
          },
        ]}
      />
      <Modal title="补填或更正公司主体" open={!!companyProjectId} onCancel={() => setCompanyProjectId(undefined)} footer={null} destroyOnHidden width={640}>
        {companyProjectId && <ProjectCompanyEditor projectId={companyProjectId} customerId={customerId} onDenied={state.deny} onCancel={() => setCompanyProjectId(undefined)} onSaved={() => { setCompanyProjectId(undefined); state.reload(); }} />}
      </Modal>
      <Modal
        title="项目客户信息"
        open={Boolean(selected)}
        destroyOnHidden
        footer={null}
        width={900}
        onCancel={() => setSelected(undefined)}
      >
        {selected && (
          <ProjectCustomerInformation
            projectId={selected}
            customerId={customerId}
            onChanged={state.reload}
          />
        )}
      </Modal>
    </>
  );
}
