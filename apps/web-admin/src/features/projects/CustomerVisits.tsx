import { useCallback, useRef, useState } from "react";
import {
  Alert,
  Button,
  Descriptions,
  Form,
  Input,
  Modal,
  Space,
  Table,
} from "antd";
import { DateInput } from "@mmos/ui";
import type { Schema } from "./api";
import { customerContactsApi } from "./customerContactsApi";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatDateTime } from "../../shared/presentation/dateTime";

type Visit = Schema["CustomerVisitOut"];
const visitFields = [
  { name: "content", label: "拜访内容", required: true },
  { name: "next_visit_ddl", label: "下次拜访 DDL", required: false },
  { name: "open_issues", label: "待闭环问题", required: false },
  { name: "remarks", label: "备注", required: false },
] as const;
function VisitSummary({ value }: { value: Record<string, unknown> }) {
  return (
    <Descriptions
      size="small"
      column={1}
      items={[
        {
          key: "visit_date",
          label: "实际拜访日期",
          children: String(value.visit_date ?? "—"),
        },
        ...visitFields.map(({ name, label }) => ({
          key: name,
          label,
          children: (
            <span style={{ whiteSpace: "pre-wrap" }}>
              {String(value[name] || "未填写")}
            </span>
          ),
        })),
      ]}
    />
  );
}
export function CustomerVisits({
  contactId,
  canManage,
}: {
  contactId: number;
  canManage: boolean;
}) {
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Visit | "new">();
  const [history, setHistory] = useState<number>();
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.visits(
          contactId,
          { offset: (page - 1) * 20, limit: 20, search: "" },
          signal,
        ),
      [contactId, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const summary = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.visitSummary(contactId, signal),
      [contactId],
    ),
    { refreshOnPermissionsChanged: true },
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Space>
        {summary.data ? (
          <span>最近拜访日期 {summary.data.last_visit_date ?? "暂无拜访"}</span>
        ) : (
          <ResourceState error={summary.error} reload={summary.reload} />
        )}
        {canManage && (
          <Button type="primary" onClick={() => setEditing("new")}>
            新增拜访
          </Button>
        )}
      </Space>
      <Table<Visit>
        rowKey="id"
        dataSource={state.data.items}
        pagination={{
          current: page,
          pageSize: 20,
          total: state.data.count,
          showSizeChanger: false,
          onChange: setPage,
        }}
        expandable={{
          expandedRowRender: (row) => <VisitSummary value={row} />,
        }}
        columns={[
          { title: "实际拜访日期", dataIndex: "visit_date" },
          {
            title: "拜访内容",
            dataIndex: "content",
            render: (value: string) => (
              <span style={{ whiteSpace: "pre-wrap" }}>{value}</span>
            ),
          },
          { title: "操作人", dataIndex: "actor_name" },
          {
            title: "操作",
            render: (_, row) => (
              <Space>
                {canManage && (
                  <Button onClick={() => setEditing(row)}>编辑拜访</Button>
                )}
                <Button onClick={() => setHistory(row.id)}>修改历史</Button>
              </Space>
            ),
          },
        ]}
      />
      <Modal
        title={editing === "new" ? "新增拜访" : "编辑拜访"}
        open={Boolean(editing)}
        destroyOnHidden
        footer={null}
        onCancel={() => setEditing(undefined)}
      >
        {editing && (
          <VisitEditor
            visit={editing === "new" ? undefined : editing}
            contactId={contactId}
            onDenied={state.deny}
            onSaved={() => {
              setEditing(undefined);
              state.reload();
              summary.reload();
            }}
          />
        )}
      </Modal>
      <Modal
        title="拜访修改历史"
        open={Boolean(history)}
        destroyOnHidden
        footer={null}
        width={1000}
        onCancel={() => setHistory(undefined)}
      >
        {history && <VisitHistory visitId={history} />}
      </Modal>
    </Space>
  );
}
function VisitEditor({
  visit,
  contactId,
  onDenied,
  onSaved,
}: {
  visit?: Visit;
  contactId: number;
  onDenied: (error: Error) => void;
  onSaved: () => void;
}) {
  const mutation = useMutation(onDenied);
  const attempt = useRef<{ content: string; key: string } | null>(null);
  return (
    <Form
      layout="vertical"
      initialValues={visit}
      disabled={mutation.pending}
      onFinish={(
        values: Omit<Schema["CustomerVisitCreate"], "idempotency_key">,
      ) => {
        const fields = {
          ...values,
          content: values.content.trim(),
          next_visit_ddl: values.next_visit_ddl ?? "",
          open_issues: values.open_issues ?? "",
          remarks: values.remarks ?? "",
        };
        const content = JSON.stringify(fields);
        if (attempt.current?.content !== content)
          attempt.current = { content, key: createIdempotencyKey() };
        const idempotency_key = attempt.current.key;
        void mutation.run(
          () =>
            visit
              ? customerContactsApi.updateVisit(visit.id, {
                  ...fields,
                  version: visit.version,
                })
              : customerContactsApi.createVisit(contactId, {
                  ...fields,
                  idempotency_key,
                }),
          onSaved,
        );
      }}
    >
      <Form.Item
        name="visit_date"
        label="实际拜访日期"
        rules={[{ required: true, message: "请选择实际拜访日期" }]}
      >
        <DateInput />
      </Form.Item>
      {visitFields.map(({ name, label, required }) => (
        <Form.Item
          key={name}
          name={name}
          label={label}
          rules={[
            { required, whitespace: required, message: `请填写${label}` },
          ]}
        >
          <Input.TextArea rows={name === "content" ? 4 : 2} />
        </Form.Item>
      ))}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Button type="primary" htmlType="submit" loading={mutation.pending}>
        保存拜访
      </Button>
    </Form>
  );
}
function VisitHistory({ visitId }: { visitId: number }) {
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.visitHistory(visitId, (page - 1) * 20, signal),
      [visitId, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <Table
      rowKey="id"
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
          title: "修改时间",
          dataIndex: "created_at",
          render: (value: string) => formatDateTime(value),
        },
        { title: "操作人", dataIndex: "actor_name" },
        {
          title: "修改前",
          dataIndex: "before",
          render: (value: Record<string, unknown>) => (
            <VisitSummary value={value} />
          ),
        },
        {
          title: "修改后",
          dataIndex: "after",
          render: (value: Record<string, unknown>) => (
            <VisitSummary value={value} />
          ),
        },
      ]}
    />
  );
}
