import { useCallback, useState } from "react";
import { Alert, Button, Form, Input, Space, Table } from "antd";
import { EntityListPage, FilterPanel } from "@enterprise-erp/ui";
import { api, type Schema } from "./api";
import { FieldInputs } from "./Fields";
import { masterDataStatusLabel, type Field } from "./fieldDefinitions";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";

const personFields: Field[] = [
  { name: "employee_no", label: "员工编号", required: true, max: 64 },
  { name: "name", label: "姓名", required: true, max: 128 },
  { name: "status", label: "状态", kind: "status", required: true },
];
const customerFields: Field[] = [
  { name: "customer_code", label: "客户编码", required: true, max: 64 },
  { name: "customer_name", label: "客户名称", required: true, max: 200 },
  { name: "project_prefix", label: "项目编号前缀", required: true, max: 16 },
  { name: "status", label: "状态", kind: "status", required: true },
];
const newCustomerName: Field = {
  name: "customer_name",
  label: "客户名称",
  required: true,
  max: 200,
};
const newCustomerStatus: Field = {
  name: "status",
  label: "状态",
  kind: "status",
  required: true,
};
type MasterValues = Schema["CustomerInput"] & Schema["PersonInput"];
type Row = {
  id: number;
  values: Partial<MasterValues>;
  code: string;
  name: string;
  status: string;
  prefix?: string | null;
};

function MasterForm({
  kind,
  row,
  onSaved,
  onDenied,
  onCancel,
}: {
  kind: "people" | "customers";
  row: Row | null;
  onSaved: () => void;
  onDenied: (error: Error) => void;
  onCancel: () => void;
}) {
  const mutation = useMutation(onDenied);
  const people = kind === "people";
  const creatingCustomer = !people && row == null;
  return (
    <Form
      layout="vertical"
      initialValues={
        row?.values ?? {
          status: "ACTIVE",
          ...(creatingCustomer
            ? {
                customer_code: "保存后自动生成",
                project_prefix: "保存后自动生成",
              }
            : {}),
        }
      }
      onFinish={(values: MasterValues) =>
        void mutation.run(async () => {
          if (people)
            return api.savePerson(
              {
                employee_no: values.employee_no,
                name: values.name,
                status: values.status,
              },
              row?.id,
            );
          if (row)
            return api.saveCustomer(
              {
                customer_code: values.customer_code,
                customer_name: values.customer_name,
                project_prefix: values.project_prefix,
                status: values.status,
              },
              row.id,
            );
          return api.saveCustomer({
            customer_name: values.customer_name,
            status: values.status,
          });
        }, onSaved)
      }
    >
      <Alert
        type="info"
        title={
          people
            ? "已关联账号的员工编号不可更改；此处维护内部人员基础资料。"
            : creatingCustomer
              ? "客户编码和项目编号前缀由系统自动生成，保存后显示在列表中。"
              : "前缀以大写字母开头，仅含大写字母和数字，最多 16 位且全局唯一。修改前缀不会重命名旧项目。"
        }
      />
      {creatingCustomer ? (
        <>
          <FieldInputs fields={[newCustomerName]} />
          <Form.Item name="customer_code" label="客户编码">
            <Input disabled />
          </Form.Item>
          <Form.Item name="project_prefix" label="项目编号前缀">
            <Input disabled />
          </Form.Item>
          <FieldInputs fields={[newCustomerStatus]} />
        </>
      ) : (
        <FieldInputs fields={people ? personFields : customerFields} />
      )}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Space>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>
          {people ? "保存人员" : "保存客户"}
        </Button>
        <Button disabled={mutation.pending} onClick={onCancel}>
          取消编辑
        </Button>
      </Space>
    </Form>
  );
}
export function MasterDataPage({ kind }: { kind: "people" | "customers" }) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const loader = useCallback(
    async (signal: AbortSignal) => {
      const query = { search, offset: (page - 1) * 20, limit: 20 };
      if (kind === "people") {
        const data = await api.people(query, signal);
        return {
          count: data.count,
          items: data.items.map((row) => ({
            id: row.person_id,
            values: {
              employee_no: row.employee_no ?? "",
              name: row.name,
              status: row.status as "ACTIVE" | "INACTIVE",
            },
            code: row.employee_no ?? "—",
            name: row.name,
            status: row.status,
          })),
        };
      }
      const data = await api.customers(query, signal);
      return {
        count: data.count,
        items: data.items.map((row) => ({
          id: row.customer_id,
          values: {
            customer_code: row.customer_code,
            customer_name: row.customer_name,
            project_prefix: row.project_prefix ?? "",
            status: row.status as "ACTIVE" | "INACTIVE",
          },
          code: row.customer_code,
          name: row.customer_name,
          status: row.status,
          prefix: row.project_prefix,
        })),
      };
    },
    [kind, search, page],
  );
  const state = useResource<{ count: number; items: Row[] }>(loader);
  if (!state.data)
    return (
      <EntityListPage title={kind === "people" ? "人员维护" : "客户管理"}>
        <ResourceState error={state.error} reload={state.reload} />
      </EntityListPage>
    );
  return (
    <LoadedMasterDataPage
      kind={kind}
      search={search}
      page={page}
      state={{ data: state.data, reload: state.reload, deny: state.deny }}
      onSearch={(value) => {
        setSearch(value);
        setPage(1);
        state.reload();
      }}
      onPageChange={(value) => {
        setPage(value);
        state.reload();
      }}
    />
  );
}

// The editable copy belongs to the current successful read. Loading or denial
// unmounts this component, discarding the copy and any pending form callbacks.
function LoadedMasterDataPage({
  kind,
  search,
  page,
  state,
  onSearch,
  onPageChange,
}: {
  kind: "people" | "customers";
  search: string;
  page: number;
  state: {
    data: { count: number; items: Row[] };
    reload: () => void;
    deny: (error: Error) => void;
  };
  onSearch: (value: string) => void;
  onPageChange: (value: number) => void;
}) {
  const [edit, setEdit] = useState<Row | null | undefined>();
  const title = kind === "people" ? "人员" : "客户";
  return (
    <EntityListPage
      title={kind === "people" ? "人员维护" : "客户管理"}
      actions={
        <Button type="primary" onClick={() => setEdit(null)}>
          新建{title}
        </Button>
      }
    >
      {edit !== undefined && (
        <MasterForm
          key={edit?.id ?? "new"}
          kind={kind}
          row={edit}
          onSaved={() => {
            setEdit(undefined);
            state.reload();
          }}
          onDenied={(error) => {
            setEdit(undefined);
            state.deny(error);
          }}
          onCancel={() => setEdit(undefined)}
        />
      )}
      <FilterPanel>
        <Input.Search
          aria-label={`搜索${title}`}
          placeholder={`搜索${title}编号或名称`}
          defaultValue={search}
          onSearch={onSearch}
        />
        <Button
          onClick={() => {
            setEdit(undefined);
            state.reload();
          }}
        >
          刷新列表
        </Button>
      </FilterPanel>
      <Table<Row>
        rowKey="id"
        dataSource={state.data.items}
        scroll={{ x: 650 }}
        locale={{ emptyText: `暂无${title}` }}
        pagination={{
          current: page,
          pageSize: 20,
          total: state.data.count,
          showSizeChanger: false,
          onChange: onPageChange,
        }}
        columns={[
          {
            title: kind === "people" ? "人员 ID" : "客户 ID",
            dataIndex: "id",
          },
          { title: "编号", dataIndex: "code" },
          {
            title: kind === "people" ? "姓名" : "客户名称",
            dataIndex: "name",
          },
          ...(kind === "customers"
            ? [{ title: "项目编号前缀", dataIndex: "prefix" }]
            : []),
          { title: "状态", dataIndex: "status", render: masterDataStatusLabel },
          {
            title: "操作",
            render: (_, row) => (
              <Button onClick={() => setEdit(row)}>编辑{title}</Button>
            ),
          },
        ]}
      />
    </EntityListPage>
  );
}
