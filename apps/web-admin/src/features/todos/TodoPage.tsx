import RecruitmentPage from "../recruitment/RecruitmentPage";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { AttendanceMonthTodo } from "../attendance-month/AttendanceMonthTodo";
import { RoutingAssignment } from "../approval-routing/RoutingAssignment";
import { personName } from "../../shared/presentation/personName";
import { useCallback, useEffect, useRef } from "react";
import { Alert, Button, Descriptions, Form, Input, Space, Table, Typography } from "antd";
import { DateInput, ReviewWorkspace, PageState } from "@mmos/ui";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { todoApi, refreshTodos } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import type { Schema } from "../projects/api";
import { safeLink } from "../projects/fieldDefinitions";
import { OutputBackfillTodo } from "./OutputBackfillTodo";
import { TodoList } from "./TodoList";
import "./todos.css";

import { AttendanceTodo } from '../attendance/AttendanceTodo';
import { SubprojectInheritance } from "../projects/SubprojectInheritance";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { QuotationActions } from "../quotations/QuotationActions";
import { QuotationSigningDetails } from "../quotations/QuotationSigningDetails";
import "../quotations/quotations.css";
import { ReviewFacts, SubmissionDetails } from "./SubmissionDetails";
import { AmendmentComparison, AmendmentDecision } from "../quotations/QuotationAmendmentReview";

type TaskDetail = Schema["AttendanceMonthTodoDetail"] | Schema["TodoDetail"] | Schema["QuotationTodoDetail"] | Schema["AcceptanceTodoDetail"] | Schema["OutputBackfillTodoDetail"] | Schema['AttendanceTodoDetail'] | Schema["QuotationAmendmentTodoDetail"];
const amendmentStatus: Record<string, string> = { APPLIED: "已生效", RETURNED: "已退回", WITHDRAWN: "已撤回" };
function isAcceptance(task: TaskDetail): task is Schema["AcceptanceTodoDetail"] { return "acceptance" in task; }

function isQuotation(task: Schema["TodoDetail"] | Schema["QuotationTodoDetail"]): task is Schema["QuotationTodoDetail"] {
  return task.type === "PROJECT_QUOTATION" && "quotation" in task;
}

const date = formatDateTime;
function todoMetadata(task: TaskDetail) {
  return [
    { key: "initiator", label: "发起人", value: task.initiator_name },
    { key: "department", label: "发起部门", value: task.initiator_department_name || "—" },
    { key: "created", label: "提交时间", value: date(task.created_at) },
    ...(task.handled_at ? [{ key: "handled", label: "处理时间", value: date(task.handled_at) }] : []),
  ];
}
function ReadonlyDecision() {
  return <div className="review-readonly"><h2>审核处理</h2><p>此待办当前不可处理，仅展示提交资料及处理记录。</p></div>;
}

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
  return <ReviewWorkspace title={task.title} description="验收审核 · 以本次提交快照为准"
    back={{ label: "返回待办中心", onClick: () => navigate("/todos") }}
    actions={task.project_id && <Button onClick={() => navigate(`/projects/${task.project_id}/acceptances`)}>查看项目验收</Button>}
    status={<EnumTag domain="todo" value={task.status} />} metadata={todoMetadata(task)} stickyDecision decisionLayout={task.can_review ? "sidebar" : "summary"} historyExpanded={!task.can_review}
    history={task.acceptance.revisions.length ? <Table rowKey="id" size="small" pagination={false} scroll={{ x: 480 }} dataSource={task.acceptance.revisions} columns={[{ title: "时间", dataIndex: "recorded_at", render: date, width: 150 }, { title: "动作", dataIndex: "action", width: 100 }, { title: "原因", dataIndex: "reason" }]} /> : <p className="review-history-empty">暂无处理记录</p>}
    decision={<>{mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {task.can_review && (task.acceptance.can_approve || task.acceptance.can_return) ? <>
        <h2>验收审核</h2>
        <Form form={form} layout="vertical" initialValues={{ period_start: task.acceptance.period_start || "", period_end: task.acceptance.period_end || "" }} disabled={mutation.pending}>
          <div className="review-period"><Form.Item name="period_start" label="审核调整开始日期"><DateInput /></Form.Item><Form.Item name="period_end" label="审核调整结束日期"><DateInput /></Form.Item></div>
          <Form.Item name="reason" label="处理原因" extra="退回时必填；修改周期时请说明原因。"><Input.TextArea showCount rows={4} maxLength={1000} /></Form.Item>
          <Space wrap>{task.acceptance.can_approve && <Button type="primary" loading={mutation.pending} disabled={mutation.pending} onClick={() => review("APPROVE")}>通过验收</Button>}{task.acceptance.can_return && <Button danger loading={mutation.pending} disabled={mutation.pending} onClick={() => review("RETURN")}>退回验收</Button>}</Space>
        </Form>
      </> : <ReadonlyDecision />}
    </>}>
    <ReviewFacts title="验收信息" fields={[
      { key: "title", label: "批次名称", value: value("title", task.acceptance.title), wide: true },
      { key: "no", label: "验收编号", value: <span className="review-identifier">{value("acceptance_no", task.acceptance.acceptance_no)}</span> },
      { key: "period", label: "验收周期", value: `${value("period_start", task.acceptance.period_start)} 至 ${value("period_end", task.acceptance.period_end)}` },
      { key: "amount", label: "金额（CNY）", value: <span className="review-number">{value("amount", task.acceptance.amount)}</span> },
    ]} />
    <ReviewFacts title="交付内容" fields={[
      { key: "quantity", label: "数据量描述", value: value("quantity_description", task.acceptance.quantity_description), wide: true },
      { key: "scope", label: "交付范围", value: value("delivery_scope", task.acceptance.delivery_scope), wide: true },
      { key: "remarks", label: "备注", value: value("remarks", task.acceptance.remarks), wide: true },
    ]} />
    <ReviewFacts title="附件与凭证" fields={[
      { key: "evidence", label: "验收截图", value: evidenceId ? <FilePreviewLink fileId={evidenceId} label="查看截图" /> : "—" },
      { key: "document", label: "验收文件", value: attachmentId ? <FilePreviewLink fileId={attachmentId} label="查看文件" /> : safeLink(documentUrl) ? <a href={documentUrl} target="_blank" rel="noreferrer">打开链接</a> : "—" },
    ]} />
  </ReviewWorkspace>;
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
  if (task.type === "RECRUITMENT_REQUEST" && task.recruitment_request_id) return <RecruitmentPage path={`/recruitment-requests/${task.recruitment_request_id}`} navigate={navigate} />;
  if ("attendance_month_change" in task) return <AttendanceMonthTodo task={task} navigate={navigate} reload={state.reload} />;
  if ('attendance_request' in task) return <AttendanceTodo task={task} navigate={navigate} reload={state.reload} deny={state.deny} />;
  if ("output_request" in task) return <OutputBackfillTodo task={task} navigate={navigate} reload={state.reload} deny={state.deny} />;
  if ("amendment" in task) return <ReviewWorkspace title={task.title} description="报价修改审核 · 通过后生效，原签单记录保留" back={{ label: "返回待办中心", onClick: () => navigate('/todos') }} actions={<Button onClick={() => navigate(`/quotations/${task.amendment.project_id}`)}>查看当前报价</Button>} status={<EnumTag domain="todo" value={task.status} />} metadata={todoMetadata(task)} stickyDecision decisionLayout={task.can_review ? "sidebar" : "summary"} historyExpanded={!task.can_review} history={<p>{task.amendment.review_reason || "暂无审核意见"}</p>} decision={<AmendmentDecision key={task.amendment.version} amendment={task.amendment} canReview={task.can_review} submitReview={body => todoApi.reviewAmendment(id, body)} onChanged={state.reload} onDenied={state.deny} />}><RoutingAssignment assignment={task} taskId={id} onSaved={state.reload} onDenied={state.deny} /><Alert type="info" showIcon title={task.amendment.status === "SUBMITTED" ? "待审核申请尚未改变当前有效报价。" : `此修改${amendmentStatus[task.amendment.status] ?? "已处理"}，原签单审核记录另行保留。`} /><ReviewFacts title="修改原因" fields={[{ key: "reason", label: "原因", value: task.amendment.reason, wide: true }]} /><AmendmentComparison before={task.amendment.before} after={task.amendment.after} history={task.amendment.history} /></ReviewWorkspace>;

  if (isAcceptance(task)) return <AcceptanceTodo task={task} navigate={navigate} reload={state.reload} deny={state.deny} />;
  const quotationTask = isQuotation(task);
  const child = !quotationTask && task.application?.project_type === "SUBPROJECT" ? task.application : undefined;
  const childSnapshot = !quotationTask && (task.application?.project_type ?? task.submitted_snapshot.project_type) === "SUBPROJECT";
  const canApprove = isQuotation(task) || task.application?.can_approve;
  const canReturn = isQuotation(task) || task.application?.can_return;
  const subjectVersion = isQuotation(task) ? task.quotation.version : task.application?.version ?? 0;
  const records = isQuotation(task) ? task.quotation.events.filter(event => ["APPROVE", "RETURN"].includes(event.action)).map(event => ({ round: task.round, decided_at: event.recorded_at, decision: event.action === "APPROVE" ? "APPROVED" : "RETURNED", reviewer_id: event.actor_id, reviewer_name: event.actor_name, reason: event.reason })) : task.application?.review_history ?? task.review_history ?? [];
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
  return <ReviewWorkspace className={quotationTask ? "quotation-todo-workspace" : ""} title={task.title} description={`${childSnapshot ? Number(task.submitted_snapshot.flow_revision ?? 1) >= 7 ? "子项目立项审核" : "子项目立项审核（含报价）" : quotationTask ? "报价审核" : "立项审核"} · 第 ${task.round} 次提交`}
    back={{ label: "返回待办中心", onClick: () => navigate("/todos") }}
    actions={<Space wrap>{quotationTask && task.project_id && <Button onClick={() => navigate(`/quotations/${task.project_id}`)}>查看项目报价</Button>}{child?.can_view_project && child.project_id && <Button onClick={() => navigate(`/projects/${child.project_id}`)}>查看项目</Button>}</Space>}
    status={<EnumTag domain="todo" value={task.status} />} metadata={todoMetadata(task)}
    stickyDecision={!quotationTask || !task.quotation.requires_signing_confirmation}
    decisionLayout={!task.can_review ? "summary" : quotationTask && task.quotation.requires_signing_confirmation ? "inline" : "sidebar"}
    historyExpanded={!task.can_review}

    history={<>{quotationTask && <QuotationSigningDetails quote={task.quotation} />}{records.length ? <Table rowKey={(row) => `${row.round}-${row.decided_at}`} size="small" dataSource={records} pagination={false} scroll={{ x: 520 }} columns={[
      { title: "时间", dataIndex: "decided_at", render: date, width: 150 },
      { title: "操作", dataIndex: "decision", width: 90, render: (value: string) => <EnumTag domain="todo" value={value} /> },
      { title: "操作人", dataIndex: "reviewer_name", render: personName, width: 90 },
      { title: "原因", dataIndex: "reason" },
    ]} /> : <p className="review-history-empty">暂无处理记录</p>}</>}
    decision={<>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {quotationTask
        ? task.can_review && task.quotation.capabilities.can_review
          ? <QuotationActions key={`${task.quotation.quote_id}-${task.quotation.version}`} quote={task.quotation} onChanged={state.reload} onDenied={state.deny} submitReview={body => todoApi.reviewQuotation(id, body)} />
          : <ReadonlyDecision />
        : task.can_review && (canApprove || canReturn) ? <>
          <h2>立项审核</h2>
          <Form form={form} layout="vertical" disabled={mutation.pending}>
            <Form.Item name="reason" label="处理原因" extra="退回时必填；通过时可填写审核意见。"><Input.TextArea showCount rows={4} maxLength={1000} /></Form.Item>
            <Space wrap>{canApprove && <Button type="primary" loading={mutation.pending} disabled={mutation.pending} onClick={() => review("APPROVE")}>通过并立项</Button>}{canReturn && <Button danger loading={mutation.pending} disabled={mutation.pending} onClick={() => review("RETURN")}>退回申请</Button>}</Space>
          </Form>
        </> : <ReadonlyDecision />}
    </>}>
    {task.can_review && task.status === "PENDING" && records.at(-1)?.decision === "RETURNED" && <Alert type="warning" showIcon title="最近一次退回意见" description={String(records.at(-1)?.reason || "未填写原因")} />}
    <RoutingAssignment assignment={task} taskId={id} onSaved={state.reload} onDenied={state.deny} />
    {childSnapshot && <><Descriptions bordered column={{ xs: 1, sm: 2 }} items={[{ key: "name", label: "子项目名称", children: String(task.submitted_snapshot.project_name ?? "—") }, { key: "pm", label: "子项目 PM", children: String(task.submitted_snapshot.pm_name ?? "—") }, ...(Number(task.submitted_snapshot.flow_revision ?? 1) >= 7 ? [] : [{ key: "method", label: "计价方式", children: String((task.submitted_snapshot.quotation as Record<string, unknown> | undefined)?.pricing_method ?? "—") }, { key: "price", label: "单价（CNY）", children: String((task.submitted_snapshot.quotation as Record<string, unknown> | undefined)?.unit_price ?? "—") }])]} /><SubprojectInheritance compact snapshot={{ ...task.submitted_snapshot, pm_name: undefined }} /><Typography.Paragraph type="secondary">由具备当前权限和数据范围的候选审核人处理，发起人不能自审。</Typography.Paragraph></>}

    {!childSnapshot && <SubmissionDetails snapshot={task.submitted_snapshot} quotation={quotationTask} />}
  </ReviewWorkspace>;
}

export default function TodoPage({ path, navigate, canManageSigning = false, canViewInvoiceTasks = false, canProcessInvoices = false }: { path: string; navigate: (path: string) => void; canManageSigning?: boolean; canViewInvoiceTasks?: boolean; canProcessInvoices?: boolean }) {
  if (path === "/todos") return <TodoList navigate={navigate} canManageSigning={canManageSigning} canViewInvoiceTasks={canViewInvoiceTasks} canProcessInvoices={canProcessInvoices} />;

  const match = /^\/todos\/(\d+)$/.exec(path);
  return match ? <TodoDetail key={match[1]} id={Number(match[1])} navigate={navigate} /> : <PageState state="forbidden" />;
}
