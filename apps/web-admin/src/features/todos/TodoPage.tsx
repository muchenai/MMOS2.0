import { personName } from "../../shared/presentation/personName";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Space, Table, Tabs, Typography } from "antd";
import { EntityListPage, ObjectDetailPage, PageState, ValueTag } from "@mmos/ui";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { todoApi, refreshTodos, type TodoTab } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import type { Schema } from "../projects/api";
import { safeLink } from "../projects/fieldDefinitions";
import { OutputBackfillTodo } from "./OutputBackfillTodo";
import { OutputNotices } from "./OutputNotices";
import { ProjectNotifications } from "./ProjectNotifications";
import { AttendanceTodo } from '../attendance/AttendanceTodo';
import { SubprojectInheritance } from "../projects/SubprojectInheritance";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

type TaskDetail = Schema["TodoDetail"] | Schema["QuotationTodoDetail"] | Schema["AcceptanceTodoDetail"] | Schema["OutputBackfillTodoDetail"] | Schema['AttendanceTodoDetail'];
function isAcceptance(task: TaskDetail): task is Schema["AcceptanceTodoDetail"] { return "acceptance" in task; }

function isQuotation(task: Schema["TodoDetail"] | Schema["QuotationTodoDetail"]): task is Schema["QuotationTodoDetail"] {
  return task.type === "PROJECT_QUOTATION" && "quotation" in task;
}

const labels: Record<string, string> = { project_name: "项目名称", name: "需求名称", main_project_name: "主项目名称", customer_name: "客户", customer_id: "客户编号", customer_manager: "客户经理", task_type: "任务类型", start_date: "起始日期", terminal: "终端", security_level: "密级", pa: "PA", qa_lead: "QA 负责人", deputy_pm: "代理 PM", mentor_pm: "带教 PM", risk_level: "风险等级", project_tag: "项目标记", purpose: "创建用途", pm_name: "PM" };
const date = formatDateTime;

function AcceptanceTodo({ task, navigate, reload, deny }: { task: Schema["AcceptanceTodoDetail"]; navigate: (path: string) => void; reload: () => void; deny: (error: Error) => void }) {
  const mutation = useMutation(deny);
  const [form] = Form.useForm<{ reason: string; period_start: string; period_end: string }>();
  const snapshot = task.submitted_snapshot;
  const value = (key: string, fallback: unknown = "—") => String(snapshot[key] ?? fallback ?? "—");
  const evidenceId = Number(snapshot.evidence_file_id ?? task.acceptance.evidence_file_id ?? 0);
  const attachmentId = Number(snapshot.acceptance_file_id ?? task.acceptance.acceptance_file_id ?? 0);
  const documentUrl = value("acceptance_url", task.acceptance.acceptance_url || "");
  const review = (decision: "APPROVE" | "RETURN") => {
    if (!task.can_review || !(decision === "APPROVE" ? task.acceptance.can_approve : task.acceptance.can_return)) return;
    const reason = (form.getFieldValue("reason") || "").trim();
    if (decision === "RETURN" && !reason) { form.setFields([{ name: "reason", errors: ["请填写退回原因"] }]); return; }
    const start = form.getFieldValue("period_start") || "";
    const end = form.getFieldValue("period_end") || "";
    if (start && end && end < start) { form.setFields([{ name: "period_end", errors: ["结束日期不能早于开始日期"] }]); return; }
    const period = start !== (task.acceptance.period_start || "") || end !== (task.acceptance.period_end || "") ? { period_start: start || null, period_end: end || null } : {};
    void mutation.run(() => todoApi.review(task.id, task.acceptance.version, decision, reason, period), () => { refreshTodos(); reload(); });
  };
  return <ObjectDetailPage title={task.title} description="验收审核 · 以本次提交快照为准" actions={<Space><Button onClick={() => navigate("/todos")}>返回待办中心</Button>{task.project_id && <Button onClick={() => navigate(`/projects/${task.project_id}/acceptances`)}>查看项目验收</Button>}</Space>}>
    <Descriptions bordered items={[{ key: "status", label: "待办状态", children: <EnumTag domain="todo" value={task.status} /> }, { key: "initiator", label: "发起人", children: task.initiator_name }, { key: "created", label: "提交时间", children: date(task.created_at) }, { key: "handled", label: "处理时间", children: date(task.handled_at) }]} />
    <Typography.Title level={4}>提交快照</Typography.Title>
    <Descriptions bordered column={2} items={[
      { key: "no", label: "验收编号", children: value("acceptance_no", task.acceptance.acceptance_no) },
      { key: "title", label: "批次名称", children: value("title", task.acceptance.title) },
      { key: "period", label: "验收周期", children: `${value("period_start", task.acceptance.period_start)} 至 ${value("period_end", task.acceptance.period_end)}` },
      { key: "quantity", label: "数据量描述", children: value("quantity_description", task.acceptance.quantity_description) },
      { key: "amount", label: "金额（CNY）", children: value("amount", task.acceptance.amount) },
      { key: "evidence", label: "验收截图", children: evidenceId ? <a href={`/api/v1/integrations/files/${evidenceId}/download`} target="_blank" rel="noreferrer">查看截图</a> : "—" },
      { key: "document", label: "验收文件", children: attachmentId ? <a href={`/api/v1/integrations/files/${attachmentId}/download`} target="_blank" rel="noreferrer">下载文件</a> : safeLink(documentUrl) ? <a href={documentUrl} target="_blank" rel="noreferrer">打开链接</a> : "—" },
      { key: "scope", label: "交付范围", children: value("delivery_scope", task.acceptance.delivery_scope) },
      { key: "remarks", label: "备注", children: value("remarks", task.acceptance.remarks) },
    ]} />
    <Typography.Title level={4}>处理记录</Typography.Title>
    <Table rowKey="id" size="small" pagination={false} dataSource={task.acceptance.revisions} columns={[{ title: "时间", dataIndex: "recorded_at", render: date }, { title: "动作", dataIndex: "action" }, { title: "原因", dataIndex: "reason" }]} />
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    {task.can_review && (task.acceptance.can_approve || task.acceptance.can_return) && <Form form={form} layout="vertical" initialValues={{ period_start: task.acceptance.period_start || "", period_end: task.acceptance.period_end || "" }} disabled={mutation.pending}>
      <Space wrap><Form.Item name="period_start" label="审核调整开始日期"><Input type="date" /></Form.Item><Form.Item name="period_end" label="审核调整结束日期"><Input type="date" /></Form.Item></Space>
      <Form.Item name="reason" label="处理原因" extra="退回时必填；修改周期时请说明原因。"><Input.TextArea rows={3} maxLength={1000} /></Form.Item>
      <Space>{task.acceptance.can_approve && <Button type="primary" loading={mutation.pending} disabled={mutation.pending} onClick={() => review("APPROVE")}>通过验收</Button>}{task.acceptance.can_return && <Button danger loading={mutation.pending} disabled={mutation.pending} onClick={() => review("RETURN")}>退回验收</Button>}</Space>
    </Form>}
  </ObjectDetailPage>;
}

function TodoDetail({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => todoApi.detail(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  const [form] = Form.useForm<{ reason: string }>();
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const authorityRevision = useRef(0);
  useEffect(() => {
    const changed = () => { authorityRevision.current++; };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, changed);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, changed);
  }, []);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const task = state.data;
  if ('attendance_request' in task) return <AttendanceTodo task={task} navigate={navigate} reload={state.reload} deny={state.deny} />;
  if ("output_request" in task) return <OutputBackfillTodo task={task} navigate={navigate} reload={state.reload} deny={state.deny} />;
  if (isAcceptance(task)) return <AcceptanceTodo task={task} navigate={navigate} reload={state.reload} deny={state.deny} />;
  const quotationTask = isQuotation(task);
  const child = !quotationTask && task.application.project_type === "SUBPROJECT" ? task.application : undefined;
  const canApprove = isQuotation(task) || task.application.can_approve;
  const canReturn = isQuotation(task) || task.application.can_return;
  const subjectVersion = isQuotation(task) ? task.quotation.version : task.application.version;
  const records = isQuotation(task) ? task.quotation.events.filter(event => ["APPROVE", "RETURN"].includes(event.action)).map(event => ({ round: task.round, decided_at: event.recorded_at, decision: event.action === "APPROVE" ? "APPROVED" : "RETURNED", reviewer_id: event.actor_id, reviewer_name: event.actor_name, reason: event.reason })) : task.application.review_history;
  const snapshotLabels: Record<string, string> = { ...labels, ...(quotationTask ? { pricing_method: "计价方式", unit_price: "单价（CNY）", project_plan: "项目计划", theoretical_output: "理论产值", profit_url: "理论利润测算表", profit_file_id: "理论利润测算表附件" } : {}) };
  const review = (decision: "APPROVE" | "RETURN") => {
    if (!task.can_review || !(decision === "APPROVE" ? canApprove : canReturn) || mutation.pending) return;
    const reason = (form.getFieldValue("reason") ?? "").trim();
    if (decision === "RETURN" && !reason) {
      form.setFields([{ name: "reason", errors: ["请填写退回原因"] }]);
      return;
    }
    const content = JSON.stringify({ id, subjectVersion, decision, reason });
    if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
    const revision = authorityRevision.current;
    void mutation.run(
      () => todoApi.review(id, subjectVersion, decision, reason, child ? { idempotency_key: attempt.current!.key } : {}),
      () => { refreshTodos(); if (revision === authorityRevision.current) state.reload(); },
    );
  };
  return <ObjectDetailPage title={task.title} description={`${child ? "子项目立项审核（含报价）" : quotationTask ? "报价审核" : "立项审核"} · 第 ${task.round} 次提交`} actions={<Space wrap><Button onClick={() => navigate("/todos")}>返回待办中心</Button>{quotationTask && task.project_id && <Button onClick={() => navigate(`/quotations/${task.project_id}`)}>查看项目报价</Button>}{child?.project_id && <Button onClick={() => navigate(`/projects/${child.project_id}`)}>查看项目</Button>}</Space>}>
    <Descriptions bordered items={[
      { key: "status", label: "待办状态", children: <EnumTag domain="todo" value={task.status} /> },
      { key: "initiator", label: "发起人", children: task.initiator_name },
      { key: "department", label: "发起部门", children: task.initiator_department_name || "—" },
      { key: "created", label: "提交时间", children: date(task.created_at) },
      { key: "handled", label: "处理时间", children: date(task.handled_at) },
    ]} />
    <Typography.Title level={4}>提交快照</Typography.Title>
    <Typography.Paragraph type="secondary">以下资料保留本次提交时的内容。</Typography.Paragraph>
    {child && <><Descriptions bordered column={{ xs: 1, sm: 2 }} items={[{ key: "name", label: "子项目名称", children: String(task.submitted_snapshot.project_name ?? "—") }, { key: "pm", label: "子项目 PM", children: String(task.submitted_snapshot.pm_name ?? "—") }, { key: "method", label: "计价方式", children: String((task.submitted_snapshot.quotation as Record<string, unknown> | undefined)?.pricing_method ?? "—") }, { key: "price", label: "单价（CNY）", children: String((task.submitted_snapshot.quotation as Record<string, unknown> | undefined)?.unit_price ?? "—") }]} /><SubprojectInheritance snapshot={{ ...task.submitted_snapshot, pm_name: undefined }} /><Typography.Paragraph type="secondary">由具备当前权限和数据范围的 PMO 审核人处理，发起人不能自审。</Typography.Paragraph></>}
    {!child &&
    <Descriptions bordered column={2} items={Object.entries(task.submitted_snapshot).filter(([key]) => key in snapshotLabels).map(([key, value]) => ({ key, label: snapshotLabels[key], children: key === "profit_url" && typeof value === "string" && safeLink(value) ? <Typography.Link href={value} target="_blank" rel="noopener noreferrer">查看测算表</Typography.Link> : key === "profit_file_id" && value != null ? `已关联附件 #${String(value)}` : key === "task_type" || key === "security_level" ? <ValueTag label={String(value || "—")} detail={key === "security_level" ? "密级仅作标记，不控制访问权限" : String(value || "")} /> : String(value ?? "—") }))} />
    }
    <Typography.Title level={4}>处理记录</Typography.Title>
    <Table scroll={{ x: 620 }} rowKey={(row) => `${row.round}-${row.decided_at}`} dataSource={records} pagination={false} columns={[
      { title: "时间", dataIndex: "decided_at", render: date },
      { title: "操作", dataIndex: "decision", render: (value: string) => <EnumTag domain="todo" value={value} /> },
      { title: "操作人", dataIndex: "reviewer_name", render: personName },
      { title: "原因", dataIndex: "reason" },
    ]} />
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    {task.can_review && (canApprove || canReturn) && <Form form={form} layout="vertical" disabled={mutation.pending}>
      <Form.Item name="reason" label="处理原因" extra="退回时必填；通过时可填写审核意见。"><Input.TextArea rows={3} maxLength={1000} /></Form.Item>
      <Space>{canApprove && <Button type="primary" loading={mutation.pending} disabled={mutation.pending} onClick={() => review("APPROVE")}>{quotationTask ? "通过报价" : "通过并立项"}</Button>}{canReturn && <Button danger loading={mutation.pending} disabled={mutation.pending} onClick={() => review("RETURN")}>{quotationTask ? "退回报价" : "退回申请"}</Button>}</Space>
    </Form>}
  </ObjectDetailPage>;
}

function TodoList({ navigate, canViewOutputTasks }: { navigate: (path: string) => void; canViewOutputTasks: boolean }) {
  const [tab, setTab] = useState<TodoTab | "NOTIFICATIONS" | "OUTPUT_NOTICES">("PENDING");
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => ["NOTIFICATIONS", "OUTPUT_NOTICES"].includes(tab) ? Promise.resolve({ count: 0, items: [] }) : todoApi.list(tab as TodoTab, (page - 1) * 20, signal), [tab, page]), { refreshOnPermissionsChanged: true });
  return <EntityListPage title="待办中心" description="查看立项、报价、验收审核及项目通知。">
    <Tabs activeKey={tab} onChange={(value) => { setTab(value as TodoTab | "NOTIFICATIONS" | "OUTPUT_NOTICES"); setPage(1); }} items={[{ key: "PENDING", label: "待我处理" }, { key: "HANDLED", label: "我已处理" }, { key: "INITIATED", label: "我发起的" }, { key: "NOTIFICATIONS", label: "项目通知" }, { key: "OUTPUT_NOTICES", label: "产出通知" }]} />
    {tab === "OUTPUT_NOTICES" ? <OutputNotices navigate={navigate} canViewTasks={canViewOutputTasks} /> : tab === "NOTIFICATIONS" ? <ProjectNotifications navigate={navigate} /> : <>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table onRow={(row) => clickableRow(() => navigate(`/todos/${row.id}`))} rowKey="id" dataSource={state.data.items} scroll={{ x: 700 }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
      { title: "项目名称", dataIndex: "title" },
      { title: "类型", render: (_, row) => <ValueTag label={row.type === 'PROJECT_MONTHLY_ATTENDANCE' ? '项目出勤审核' : row.type === "PROJECT_OUTPUT_BACKFILL" ? "产出补采审核" : row.type === "PROJECT_QUOTATION" ? "报价审核" : row.type === "PROJECT_ACCEPTANCE" ? "验收审核" : "立项审核"} /> },
      { title: "客户", dataIndex: "customer_name" },
      { title: "发起人", dataIndex: "initiator_name" },
      { title: "发起部门", dataIndex: "initiator_department_name" },
      { title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="todo" value={value} /> },
      { title: "提交轮次", dataIndex: "round" },
      { title: "提交时间", dataIndex: "created_at", render: date },
      { title: "处理时间", dataIndex: "handled_at", render: date },
      { title: "操作", render: (_, row) => <Button type="link" onClick={() => navigate(`/todos/${row.id}`)}>{row.can_review ? "处理" : "查看详情"}</Button> },
    ]} />}</>}
  </EntityListPage>;
}

export default function TodoPage({ path, navigate, canViewOutputTasks = false }: { path: string; navigate: (path: string) => void; canViewOutputTasks?: boolean }) {
  if (path === "/todos") return <TodoList navigate={navigate} canViewOutputTasks={canViewOutputTasks} />;
  const match = /^\/todos\/(\d+)$/.exec(path);
  return match ? <TodoDetail key={match[1]} id={Number(match[1])} navigate={navigate} /> : <PageState state="forbidden" />;
}
import { clickableRow } from "@mmos/ui";
