import { useCallback, useState } from "react";
import {
  Alert,
  Button,
  Divider,
  Form,
  Input,
  Space,
  Table,
  Select,
  Tag,
} from "antd";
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
  readOnly = false,
}: {
  id: number;
  navigate: (path: string) => void;
  readOnly?: boolean;
}) {
  const loader = useCallback(
    (signal: AbortSignal) => api.requirement(id, signal),
    [id],
  );
  const state = useResource(loader);
  const [editing, setEditing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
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
          {row.status !== "AVAILABLE" && row.status !== "CLAIMED" && (
            <Button
              loading={submitting}
              onClick={async () => {
                setSubmitting(true);
                try {
                  await api.submitRequirement(row.id, row.version);
                  refresh();
                } finally {
                  setSubmitting(false);
                }
              }}
            >
              提交校验
            </Button>
          )}
          {!readOnly && (
            <Button onClick={() => setEditing(!editing)}>
              {editing ? "取消编辑" : "编辑需求"}
            </Button>
          )}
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
  readOnly = false,
  title = "需求列表",
}: {
  navigate: (path: string) => void;
  readOnly?: boolean;
  title?: string;
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState<"ALL" | "DRAFT" | "INCOMPLETE" | "AVAILABLE" | "CLAIMED">(readOnly ? "AVAILABLE" : "ALL");
  const claimMutation = useMutation();
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.requirements(
        { search, offset: (page - 1) * 20, limit: 20, status: status === "ALL" ? undefined : status },
        signal,
      ),
    [search, page, status],
  );
  const state = useResource(loader);
  const statusOf = (value?: string) => (value === "ACTIVE" ? "DRAFT" : (value ?? "DRAFT"));
  return (
    <EntityListPage
      title={title}
      actions={
        !readOnly && (
          <Button type="primary" onClick={() => navigate("/requirements/new")}>
            创建需求
          </Button>
        )
      }
    >
      <FilterPanel>
        {!readOnly && <Select
          aria-label="需求状态"
          value={status}
          style={{ minWidth: 160 }}
          onChange={(value) => {
            setStatus(value);
            setPage(1);
          }}
          options={[
            { value: "ALL", label: "全部状态" },
            { value: "DRAFT", label: "草稿" },
            { value: "INCOMPLETE", label: "待补充" },
            { value: "AVAILABLE", label: "可承接" },
            { value: "CLAIMED", label: "已承接" },
          ]}
        />}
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
            {
              title: "状态",
              dataIndex: "status",
              render: (value: string | undefined) => (
                <Tag>
                  {{
                    DRAFT: "草稿",
                    ACTIVE: "草稿",
                    INCOMPLETE: "待补充",
                    AVAILABLE: "可承接",
                    CLAIMED: "已承接",
                  }[value ?? "DRAFT"] ?? value ?? "草稿"}
                </Tag>
              ),
            },
            { title: "版本", dataIndex: "version" },
            ...(readOnly
              ? [
                  {
                    title: "操作",
                    key: "actions",
                    render: (_: unknown, row: Schema["RequirementListItem"]) =>
                      statusOf(row.status) === "AVAILABLE" ? (
                        <Button
                          loading={claimMutation.pending}
                          onClick={() =>
                            void claimMutation.run(
                              () =>
                                api.claimRequirement(
                                  row.id,
                                  row.version,
                                  `claim-${row.id}-${Date.now()}`,
                                ),
                              (application) => navigate(`/applications/${application.id}`),
                            )
                          }
                        >
                          承接需求
                        </Button>
                      ) : null,
                  },
                ]
              : []),
          ]}
        />
      )}
      {claimMutation.error && (
        <Alert type="error" title={claimMutation.error.message} />
      )}
    </EntityListPage>
  );
}
