import { useCallback, useEffect, useRef, useState } from "react";
import dayjs from "dayjs";
import {
  Alert,
  Button,
  Card,
  Empty,
  Descriptions,
  Form,
  Input,
  Modal,
  Pagination,
  Space,
  Table,
  Timeline,
  Typography,
} from "antd";
import { DateInput } from "@mmos/ui";
import type { Schema } from "./api";
import { customerContactsApi } from "./customerContactsApi";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { companyLabel } from "./customerContactDefinitions";

import "./customer-visits.css";

type Visit = Schema["CustomerVisitOut"];
const visitFields = [
  { name: "content", label: "拜访内容", required: true, placeholder: "请填写本次拜访沟通内容" },
  { name: "next_visit_ddl", label: "下次拜访计划", required: false, placeholder: "选填，记录下次拜访计划或时间" },
  { name: "open_issues", label: "待闭环问题", required: false, placeholder: "选填，记录待跟进闭环的问题" },
  { name: "remarks", label: "拜访备注", required: false, placeholder: "选填，其他拜访备注" },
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
  onChanged,
}: {
  contactId: number;
  canManage: boolean;
  onChanged?: () => void;
}) {
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Visit | "new">();
  const [savingVisit, setSavingVisit] = useState(false);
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
      <div className="customer-visits-toolbar">
        <div>
          <Typography.Title level={5} style={{ margin: 0 }}>拜访信息</Typography.Title>
          <Typography.Text type="secondary">每次拜访独立保存，可查看历次沟通内容与更正记录。</Typography.Text>
        </div>
        {canManage && <Button type="primary" onClick={() => setEditing("new")}>新增拜访</Button>}
      </div>
      {summary.data ? (
        <div className="customer-visits-summary">
          <strong>最近拜访日期 {summary.data.last_visit_date ?? "暂无拜访"}</strong>
          <Typography.Text type="secondary">按实际拜访日期自动更新</Typography.Text>
        </div>
      ) : <ResourceState error={summary.error} reload={summary.reload} />}
      {state.data.items.length ? (
        <Timeline className="customer-visits-timeline" items={state.data.items.map((row) => ({
          key: row.id,
          content: (
            <Card size="small" className="customer-visit-card">
              <div className="customer-visits-toolbar">
                <Typography.Text strong className="customer-visit-date">{row.visit_date}</Typography.Text>
                <Space wrap size={4}>
                  {canManage && <Button type="link" onClick={() => setEditing(row)}>更正记录</Button>}
                  <Button type="link" onClick={() => setHistory(row.id)}>修改历史</Button>
                </Space>
              </div>
              <p className="customer-visit-content">{row.content}</p>
              <Typography.Text type="secondary">当时公司主体：{companyLabel(row.company_snapshot)}</Typography.Text>
              <Descriptions
                size="small"
                column={1}
                items={visitFields.filter(({ name }) => name !== "content").map(({ name, label }) => ({
                  key: name,
                  label,
                  children: <span className="customer-visit-text">{row[name] || "未填写"}</span>,
                }))}
              />
              <div className="customer-visit-meta">
                <span>记录人：{row.actor_name || "—"}</span>
                <span>更新时间：{formatDateTime(row.updated_at)}</span>
              </div>
            </Card>
          ),
        }))} />
      ) : <Empty description="暂无拜访记录" image={Empty.PRESENTED_IMAGE_SIMPLE} />}
      {state.data.count > 20 && (
        <Pagination
          className="customer-visits-pagination"
          current={page}
          pageSize={20}
          total={state.data.count}
          showSizeChanger={false}
          onChange={setPage}
        />
      )}
      <Modal
        title={editing === "new" ? "新增拜访" : "编辑拜访"}
        open={Boolean(editing)}
        destroyOnHidden
        footer={null}
        closable={!savingVisit}
        keyboard={!savingVisit}
        mask={{ closable: !savingVisit }}
        onCancel={() => { if (!savingVisit) setEditing(undefined); }}
      >
        {editing && (
          <VisitEditor
            visit={editing === "new" ? undefined : editing}
            contactId={contactId}
            onCancel={() => setEditing(undefined)}
            onPendingChange={setSavingVisit}
            onDenied={state.deny}
            onSaved={() => {
              setEditing(undefined);
              state.reload();
              summary.reload();
              onChanged?.();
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
  onCancel,
  onPendingChange,
  onDenied,
  onSaved,
}: {
  visit?: Visit;
  contactId: number;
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
          next_visit_ddl: (values.next_visit_ddl ?? "").trim(),
          open_issues: (values.open_issues ?? "").trim(),
          remarks: (values.remarks ?? "").trim(),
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
        validateFirst
        rules={[
          { required: true, message: "请选择实际拜访日期" },
          {
            validator: (_, value: unknown) => {
              if (typeof value !== "string" || !value.trim()) return Promise.resolve();
              return value.trim() > dayjs().format("YYYY-MM-DD")
                ? Promise.reject(new Error("实际拜访日期不能晚于今天"))
                : Promise.resolve();
            },
          },
        ]}
      >
        <DateInput disabledDate={(current) => Boolean(current && current.isAfter(dayjs(), "day"))} />
      </Form.Item>
      {visitFields.map(({ name, label, required, placeholder }) => (
        <Form.Item
          key={name}
          name={name}
          label={label}
          rules={[
            { required, whitespace: required, message: `请填写${label}` },
          ]}
        >
          <Input.TextArea rows={name === "content" ? 4 : 2} placeholder={placeholder} />
        </Form.Item>
      ))}
      {mutation.error && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 12 }} />}
      <div className="customer-modal-actions">
        <Button disabled={mutation.pending} onClick={onCancel}>
          取消
        </Button>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>
          保存拜访
        </Button>
      </div>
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
