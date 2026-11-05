import { useCallback, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Space, Table, Tabs, Tag } from "antd";
import type { Schema } from "./api";
import { customerContactsApi } from "./customerContactsApi";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { RemoteSelect } from "./RemoteSelect";
import { CustomerVisits } from "./CustomerVisits";
import { ProjectCustomerInformation } from "./ProjectCustomerInformation";
import {
  contactNames,
  customerContactRoles,
  customerTypeLabel,
} from "./customerContactDefinitions";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";

type Contact = Schema["CustomerContactOut"];
export function CustomerContacts({
  customerId,
  customerName,
}: {
  customerId: number;
  customerName: string;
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
      capabilities={authority.data}
    />
  );
}
function ContactList({
  customerId,
  customerName,
  capabilities,
}: {
  customerId: number;
  customerName: string;
  capabilities: Schema["CustomerContactCapabilities"];
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Contact | "new">();
  const [selected, setSelected] = useState<Contact>();
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.list(
          customerId,
          { search, offset: (page - 1) * 20, limit: 20 },
          signal,
        ),
      [customerId, search, page],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Space>
        <Input.Search
          aria-label="搜索客户联系人"
          placeholder="按姓名搜索联系人"
          allowClear
          onSearch={(value) => {
            setSearch(value);
            setPage(1);
          }}
        />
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
        onCancel={() => setEditing(undefined)}
      >
        {editing && (
          <ContactEditor
            contact={editing === "new" ? undefined : editing}
            customerId={customerId}
            customerName={customerName}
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
  customerName,
  onDenied,
  onSaved,
}: {
  contact?: Contact;
  customerId: number;
  customerName: string;
  onDenied: (error: Error) => void;
  onSaved: () => void;
}) {
  const mutation = useMutation(onDenied);
  const attempt = useRef<{ content: string; key: string } | null>(null);
  return (
    <Form
      layout="vertical"
      initialValues={contact ?? { customer_id: customerId }}
      disabled={mutation.pending}
      onFinish={(values: { customer_id: number; name: string }) => {
        const fields = {
          customer_id: values.customer_id,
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
      <Form.Item name="customer_id" label="客户" rules={[{ required: true }]}>
        <RemoteSelect
          kind="customers"
          loadOptions={customerContactsApi.customerOptions}
          initialLabel={contact?.customer_name ?? customerName}
        />
      </Form.Item>
      <Form.Item
        name="name"
        label="姓名"
        rules={[
          { required: true, whitespace: true, message: "请填写联系人姓名" },
        ]}
      >
        <Input />
      </Form.Item>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Button type="primary" htmlType="submit" loading={mutation.pending}>
        保存联系人
      </Button>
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
export function CustomerProjects({ customerId }: { customerId: number }) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number>();
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.customerProjects(
          customerId,
          { search, offset: (page - 1) * 20, limit: 20 },
          signal,
        ),
      [customerId, search, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <>
      <Input.Search
        aria-label="搜索客户项目"
        placeholder="搜索项目编号或名称"
        onSearch={(value) => {
          setSearch(value);
          setPage(1);
        }}
      />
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
            onChanged={state.reload}
          />
        )}
      </Modal>
    </>
  );
}
