import { useCallback, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Space, Table, Tabs, Typography } from "antd";
import { EntityListPage, ObjectDetailPage, PageState, ValueTag } from "@mmos/ui";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { todoApi, refreshTodos, type TodoTab } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";

const labels: Record<string, string> = { project_name: "项目名称", name: "需求名称", main_project_name: "主项目名称", customer_name: "客户", customer_id: "客户编号", customer_manager: "客户经理", task_type: "任务类型", start_date: "起始日期", terminal: "终端", security_level: "密级", pa: "PA", qa_lead: "QA 负责人", deputy_pm: "代理 PM", mentor_pm: "带教 PM", risk_level: "风险等级", project_tag: "项目标记", purpose: "创建用途", pm_name: "PM", responsible_pm_id: "PM 编号" };
const date = formatDateTime;

function TodoDetail({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => todoApi.detail(id, signal), [id]));
  const mutation = useMutation(state.deny);
  const [form] = Form.useForm<{ reason: string }>();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const task = state.data;
  const review = (decision: "APPROVE" | "RETURN") => {
    const reason = (form.getFieldValue("reason") ?? "").trim();
    if (decision === "RETURN" && !reason) {
      form.setFields([{ name: "reason", errors: ["请填写退回原因"] }]);
      return;
    }
    void mutation.run(
      () => todoApi.review(id, task.application.version, decision, reason),
      () => { refreshTodos(); state.reload(); },
    );
  };
  return <ObjectDetailPage title={task.title} description={`立项审核 · 第 ${task.round} 次提交`} actions={<Space><Button onClick={() => navigate("/todos")}>返回待办中心</Button><Button onClick={state.reload}>刷新待办</Button></Space>}>
    <Descriptions bordered items={[
      { key: "status", label: "待办状态", children: <EnumTag domain="todo" value={task.status} /> },
      { key: "initiator", label: "发起人", children: task.initiator_name },
      { key: "department", label: "发起部门", children: task.initiator_department_name || "—" },
      { key: "created", label: "提交时间", children: date(task.created_at) },
      { key: "handled", label: "处理时间", children: date(task.handled_at) },
    ]} />
    <Typography.Title level={4}>提交快照</Typography.Title>
    <Typography.Paragraph type="secondary">以下资料保留本次提交时的内容。</Typography.Paragraph>
    <Descriptions bordered column={2} items={Object.entries(task.submitted_snapshot).filter(([key]) => key in labels).map(([key, value]) => ({ key, label: labels[key], children: key === "task_type" || key === "security_level" ? <ValueTag label={String(value || "—")} detail={key === "security_level" ? "密级仅作标记，不控制访问权限" : String(value || "")} /> : String(value ?? "—") }))} />
    <Typography.Title level={4}>处理记录</Typography.Title>
    <Table rowKey={(row) => `${row.round}-${row.decided_at}`} dataSource={task.application.review_history} pagination={false} columns={[
      { title: "时间", dataIndex: "decided_at", render: date },
      { title: "操作", dataIndex: "decision", render: (value: string) => <EnumTag domain="todo" value={value} /> },
      { title: "操作人用户编号", dataIndex: "reviewer_id" },
      { title: "原因", dataIndex: "reason" },
    ]} />
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    {task.can_review && (task.application.can_approve || task.application.can_return) && <Form form={form} layout="vertical" disabled={mutation.pending}>
      <Form.Item name="reason" label="处理原因" extra="退回时必填；通过时可填写审核意见。"><Input.TextArea rows={3} maxLength={1000} /></Form.Item>
      <Space>{task.application.can_approve && <Button type="primary" loading={mutation.pending} onClick={() => review("APPROVE")}>通过并立项</Button>}{task.application.can_return && <Button danger loading={mutation.pending} onClick={() => review("RETURN")}>退回申请</Button>}</Space>
    </Form>}
  </ObjectDetailPage>;
}

function TodoList({ navigate }: { navigate: (path: string) => void }) {
  const [tab, setTab] = useState<TodoTab>("PENDING");
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => todoApi.list(tab, (page - 1) * 20, signal), [tab, page]));
  return <EntityListPage title="待办中心" description="查看立项审核任务及处理记录。">
    <Tabs activeKey={tab} onChange={(value) => { setTab(value as TodoTab); setPage(1); }} items={[{ key: "PENDING", label: "待我处理" }, { key: "HANDLED", label: "我已处理" }, { key: "INITIATED", label: "我发起的" }]} />
    <Button onClick={() => { state.reload(); refreshTodos(); }} style={{ marginBottom: 16 }}>刷新列表</Button>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table rowKey="id" dataSource={state.data.items} scroll={{ x: 700 }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
      { title: "项目名称", dataIndex: "title" },
      { title: "类型", render: () => <ValueTag label="立项审核" /> },
      { title: "客户", dataIndex: "customer_name" },
      { title: "发起人", dataIndex: "initiator_name" },
      { title: "发起部门", dataIndex: "initiator_department_name" },
      { title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="todo" value={value} /> },
      { title: "提交轮次", dataIndex: "round" },
      { title: "提交时间", dataIndex: "created_at", render: date },
      { title: "处理时间", dataIndex: "handled_at", render: date },
      { title: "操作", render: (_, row) => <Button type="link" onClick={() => navigate(`/todos/${row.id}`)}>{row.can_review ? "处理" : "查看详情"}</Button> },
    ]} />}
  </EntityListPage>;
}

export default function TodoPage({ path, navigate }: { path: string; navigate: (path: string) => void }) {
  if (path === "/todos") return <TodoList navigate={navigate} />;
  const match = /^\/todos\/(\d+)$/.exec(path);
  return match ? <TodoDetail key={match[1]} id={Number(match[1])} navigate={navigate} /> : <PageState state="forbidden" />;
}
