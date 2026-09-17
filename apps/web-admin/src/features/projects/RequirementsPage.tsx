import { useCallback, useState } from "react";
import { Alert, Button, Divider, Form, Input, Space, Table } from "antd";
import {
  EntityListPage,
  FilterPanel,
  ObjectDetailPage,
} from "@enterprise-erp/ui";
import { api, type Schema } from "./api";
import { FieldDetails, FieldInputs } from "./Fields";
import { pickFields, requirementGroups } from "./fieldDefinitions";
import { RemoteSelect } from "./RemoteSelect";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";

function RequirementForm({
  current,
  onSaved,
  onDenied,
}: {
  current?: Schema["RequirementOut"];
  onSaved: (row: Schema["RequirementOut"]) => void;
  onDenied?: (error: Error) => void;
}) {
  const mutation = useMutation(onDenied);
  return (
    <Form
      layout="vertical"
      initialValues={current}
      onFinish={(values: Record<string, unknown>) => {
        const body = {
          ...pickFields(
            requirementGroups.flatMap((group) => group.fields),
            values,
          ),
          customer_id: current?.customer_id ?? values.customer_id,
        } as Schema["RequirementInput"];
        void mutation.run(() => api.saveRequirement(body, current), onSaved);
      }}
    >
      <Alert
        type="info"
        title="客户在创建后不可修改。密级仅作为资料标记；效率、准确率与工时按业务描述填写。"
      />
      {current ? (
        <p>客户编号：{current.customer_id}（不可修改）</p>
      ) : (
        <Form.Item
          name="customer_id"
          label="客户"
          rules={[{ required: true, message: "请选择客户" }]}
        >
          <RemoteSelect kind="customers" />
        </Form.Item>
      )}
      {requirementGroups.map((group) => (
        <section key={group.title}>
          <Divider titlePlacement="left">{group.title}</Divider>
          <FieldInputs fields={group.fields} />
        </section>
      ))}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Button
        type="primary"
        htmlType="submit"
        loading={mutation.pending}
        disabled={
          !!mutation.error &&
          "status" in mutation.error &&
          mutation.error.status === 409
        }
      >
        {current ? "保存需求" : "创建需求"}
      </Button>
    </Form>
  );
}
export function RequirementCreate({
  navigate,
}: {
  navigate: (path: string) => void;
}) {
  return (
    <ObjectDetailPage
      title="创建需求"
      actions={
        <Button onClick={() => navigate("/requirements")}>返回需求列表</Button>
      }
    >
      <RequirementForm onSaved={(row) => navigate(`/requirements/${row.id}`)} />
    </ObjectDetailPage>
  );
}
export function RequirementDetail({
  id,
  navigate,
}: {
  id: number;
  navigate: (path: string) => void;
}) {
  const loader = useCallback(
    (signal: AbortSignal) => api.requirement(id, signal),
    [id],
  );
  const state = useResource(loader);
  const [editing, setEditing] = useState(false);
  const refresh = () => {
    setEditing(false);
    state.reload();
  };
  if (!state.data)
    return <ResourceState error={state.error} reload={refresh} />;
  const row = state.data;
  return (
    <ObjectDetailPage
      title={row.name}
      description={`需求版本 ${row.version} · 客户编号 ${row.customer_id}`}
      actions={
        <Space>
          <Button onClick={() => navigate("/requirements")}>
            返回需求列表
          </Button>
          <Button onClick={refresh}>刷新需求</Button>
          <Button onClick={() => setEditing(!editing)}>
            {editing ? "取消编辑" : "编辑需求"}
          </Button>
        </Space>
      }
    >
      {editing ? (
        <RequirementForm
          key={row.version}
          current={row}
          onSaved={refresh}
          onDenied={state.deny}
        />
      ) : (
        requirementGroups.map((group) => (
          <section key={group.title}>
            <Divider titlePlacement="left">{group.title}</Divider>
            <FieldDetails fields={group.fields} values={row} />
          </section>
        ))
      )}
    </ObjectDetailPage>
  );
}
export function RequirementsList({
  navigate,
}: {
  navigate: (path: string) => void;
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.requirements({ search, offset: (page - 1) * 20, limit: 20 }, signal),
    [search, page],
  );
  const state = useResource(loader);
  return (
    <EntityListPage
      title="需求管理"
      actions={
        <Button type="primary" onClick={() => navigate("/requirements/new")}>
          创建需求
        </Button>
      }
    >
      <FilterPanel>
        <Input.Search
          aria-label="搜索需求"
          placeholder="搜索需求名称"
          onSearch={(value) => {
            setSearch(value);
            setPage(1);
            state.reload();
          }}
        />
        <Button onClick={state.reload}>刷新列表</Button>
      </FilterPanel>
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          rowKey="id"
          dataSource={state.data.items}
          scroll={{ x: 600 }}
          locale={{ emptyText: "暂无需求" }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.count,
            showSizeChanger: false,
            onChange: (value) => {
              setPage(value);
              state.reload();
            },
          }}
          columns={[
            {
              title: "需求名称",
              dataIndex: "name",
              render: (value: string, row) => (
                <Button
                  type="link"
                  onClick={() => navigate(`/requirements/${row.id}`)}
                >
                  {value}
                </Button>
              ),
            },
            { title: "客户编号", dataIndex: "customer_id" },
            { title: "业务类型", dataIndex: "business_type" },
            { title: "密级标记", dataIndex: "confidentiality_level" },
            { title: "版本", dataIndex: "version" },
          ]}
        />
      )}
    </EntityListPage>
  );
}
