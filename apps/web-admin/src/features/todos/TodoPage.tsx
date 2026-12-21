import { InitiationReview } from "../projects/InitiationReview";
import { AcceptanceReview, AcceptanceReviewContext } from "../settlement/AcceptanceReview";
import { RecruitmentRequestDetail } from "../recruitment/RecruitmentRequestDetail";
import { AttendanceMonthTodo } from "../attendance-month/AttendanceMonthTodo";
import { RoutingAssignment } from "../approval-routing/RoutingAssignment";
import { personName } from "../../shared/presentation/personName";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Space, Table, Typography } from "antd";
import { ReviewWorkspace, PageState } from "@mmos/ui";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { todoApi, refreshTodos } from "./api";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import type { Schema } from "../projects/api";
import { OutputBackfillTodo } from "./OutputBackfillTodo";
import { TodoList, type TodoListProps } from "./TodoList";
import { ApprovalProgress, HandlerSummary } from "./ApprovalProgress";
import { BusinessAudit } from "../audit/BusinessAudit";
import "./todos.css";

import { SubprojectInheritance } from "../projects/SubprojectInheritance";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { QuotationActions } from "../quotations/QuotationActions";
import { QuotationSigningDetails } from "../quotations/QuotationSigningDetails";
import "../quotations/quotations.css";
import { ReviewFacts, SubmissionDetails } from "./SubmissionDetails";
import { AmendmentComparison, AmendmentDecision } from "../quotations/QuotationAmendmentReview";
import { ProjectTrainingTodo } from "./ProjectTrainingTodo";

type TaskDetail = Awaited<ReturnType<typeof todoApi.detail>>;
const amendmentStatus: Record<string, string> = { APPLIED: "已生效", RETURNED: "已退回", WITHDRAWN: "已撤回" };
function isAcceptance(task: TaskDetail): task is Schema["AcceptanceTodoDetail"] { return "acceptance" in task; }

function isQuotation(task: Schema["TodoDetail"] | Schema["QuotationTodoDetail"]): task is Schema["QuotationTodoDetail"] {
  return task.type === "PROJECT_QUOTATION" && "quotation" in task;
}

const date = formatDateTime;
function todoMetadata(task: TaskDetail) {
  return [
    { key: "initiator", label: "发起人", value: task.initiator_name },
    ...(task.submitted_by_name ? [{key:"proxy",label:"代提人",value:task.submitted_by_name}] : []),
    ...(task.current_node_name ? [{key:"node",label:task.current_node_name,value:<HandlerSummary task={task}/>}] : []),
    { key: "department", label: "发起部门", value: task.initiator_department_name || "—" },
    { key: "created", label: "提交时间", value: date(task.created_at) },
    ...(task.handled_at ? [{ key: "handled", label: "处理时间", value: date(task.handled_at) }] : []),
  ];
}
function ReadonlyDecision() {
  return <div className="review-readonly"><h2>审核处理</h2><p>此待办当前不可处理，仅展示提交资料及处理记录。</p></div>;
}

function ContractRenewalTodo({ task, navigate, reload, deny }: { task: Schema["ContractRenewalTodoDetail"]; navigate: (path: string) => void; reload: () => void; deny: (error: Error) => void }) {
  const mutation = useMutation(deny);
  const [confirmDecision, setConfirmDecision] = useState<"APPROVE" | "RETURN" | null>(null);
  const [declineReason, setDeclineReason] = useState("");
  const submit = (decision: "APPROVE" | "RETURN") => {
    if (!task.can_review || mutation.pending) return;
    const reason = decision === "RETURN" ? declineReason.trim() : "";
    void mutation.run(
      () => todoApi.review(task.id, task.renewal.version, decision, reason),
      () => {
        setConfirmDecision(null);
        setDeclineReason("");
        refreshTodos();
        reload();
      },
    );
  };
  const renewal = task.renewal;
  const reminder = renewal.reminders?.[0];
  return <ReviewWorkspace title={task.title} description="续签确认 · 当前归属PM待办"
    back={{ label: "返回待办中心", onClick: () => navigate("/todos") }}
    status={<EnumTag domain="todo" value={task.status} />} metadata={todoMetadata(task)}
    history={<p className="review-history-empty">{renewal.history?.length ? `已有 ${renewal.history.length} 条办理记录` : "暂无办理记录"}</p>}
    decision={task.can_review ? <>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      <h2>续签确认</h2>
      <Space wrap>
        <Button type="primary" loading={mutation.pending} disabled={mutation.pending} onClick={() => setConfirmDecision("APPROVE")}>同意续签</Button>
        <Button danger loading={mutation.pending} disabled={mutation.pending} onClick={() => setConfirmDecision("RETURN")}>不续签</Button>
      </Space>
      <Modal
        open={confirmDecision !== null}
        title={confirmDecision === "APPROVE" ? "确认同意续签" : "确认不续签"}
        okText={confirmDecision === "APPROVE" ? "确认同意续签" : "确认不续签"}
        cancelText="取消"
        okButtonProps={{ danger: confirmDecision === "RETURN", loading: mutation.pending }}
        cancelButtonProps={{ disabled: mutation.pending }}
        onCancel={() => { if (!mutation.pending) setConfirmDecision(null); }}
        onOk={() => { if (confirmDecision) submit(confirmDecision); }}
      >
        <Typography.Paragraph>
          {confirmDecision === "APPROVE"
            ? `确认同意「${renewal.person_name || "该员工"}」本次续签（${renewal.renewal_starts_on || "待核对"} 至 ${renewal.renewal_ends_on || "待核对"}）？提交后将进入待发放合同阶段。`
            : `确认对「${renewal.person_name || "该员工"}」提交「不续签」决定？提交后将终止本轮续签流程并通知人事处理。`}
        </Typography.Paragraph>
        {confirmDecision === "RETURN" && (
          <Form layout="vertical">
            <Form.Item label="不续签原因（选填）" htmlFor="renewal-decline-reason" extra="原因将记录至操作留痕，便于人事和后续核对。">
              <Input.TextArea
                id="renewal-decline-reason"
                rows={3}
                maxLength={500}
                showCount
                placeholder="可填写项目结束、岗位调整等原因"
                value={declineReason}
                disabled={mutation.pending}
                onChange={event => setDeclineReason(event.target.value)}
              />
            </Form.Item>
          </Form>
        )}
      </Modal>
    </> : <ReadonlyDecision />}>
    <Descriptions bordered column={{ xs: 1, sm: 2 }} items={[
      { key: "person", label: "人员", children: `${renewal.person_name || "待核对"} · ${renewal.employee_no || "暂无工号"}` },
      { key: "stage", label: "当前进度", children: renewal.stage },
      { key: "original", label: "原合同到期", children: renewal.original_ends_on || "待核对" },
      { key: "period", label: "续签期限", children: `${renewal.renewal_starts_on || "待核对"} 至 ${renewal.renewal_ends_on || "待核对"}` },
      { key: "type", label: "合同类型", children: renewal.renewal_type || "待核对" },
      { key: "decision", label: "员工意见", children: renewal.employee_decision || "已同意，待PM确认" },
      ...(reminder ? [{
        key: "reminder",
        label: "续签提醒",
        children: `${reminder.due_days < 0 ? `已逾期 ${Math.abs(reminder.due_days)} 天` : reminder.due_days === 0 ? "今日到期" : `距到期 ${reminder.due_days} 天`} · 收件人 ${reminder.recipient_name}`,
      }] : []),
    ]} />
  </ReviewWorkspace>;
}

function AcceptanceTodo({ task, navigate, reload, deny }: { task: Schema["AcceptanceTodoDetail"]; navigate: (path: string) => void; reload: () => void; deny: (error: Error) => void }) {
  return <ReviewWorkspace title={task.title} description="验收审核 · 以本次提交快照为准"
    back={{ label: "返回待办中心", onClick: () => navigate("/todos") }}
    actions={task.project_id && <Button onClick={() => navigate(`/projects/${task.project_id}/acceptances`)}>查看项目验收</Button>}
    status={<EnumTag domain="todo" value={task.status} />} metadata={todoMetadata(task)} history={null}
    decision={<AcceptanceReview batch={task.acceptance} canReview={task.can_review} submittedSnapshot={task.submitted_snapshot}
      submitReview={({ version, approve, reason, ...period }) => todoApi.review(task.id, version, approve ? "APPROVE" : "RETURN", reason, period)} onChanged={reload} onDenied={deny} />}>
    <RoutingAssignment assignment={task} taskId={task.id} onSaved={reload} onDenied={deny} />
    <AcceptanceReviewContext batch={task.acceptance} snapshot={task.submitted_snapshot} />
  </ReviewWorkspace>;
}

function TodoDetail({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => todoApi.detail(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  const [form] = Form.useForm<{ reason: string; edit_reason: string }>();
  const [reviewEdits, setReviewEdits] = useState<{version: number; changes: Record<string, unknown>}>();
  const attempt = useRef<{ content: string; key: string } | undefined>(undefined);
  const authorityRevision = useRef(0);
  useEffect(() => {
    const changed = () => { authorityRevision.current++; };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, changed);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, changed);
  }, []);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const task = state.data;
  if (task.history_only) return <ReviewWorkspace title={task.title} description={task.current_node_name || "处理记录"}
    back={{label:"返回待办中心",onClick:()=>navigate("/todos")}}
    status={<EnumTag domain="todo" value={task.status}/>} metadata={[]} history={null} decision={null}>
    <ApprovalProgress task={task}/>
    {task.type==="TRIAL_FAILURE_CONFIRM" && task.status==="PENDING" && task.project_id && <Button onClick={()=>navigate(`/trials/${task.project_id}`)}>查看试标</Button>}
  </ReviewWorkspace>;
  if ("onboarding_id" in task && task.onboarding_id) return <ReviewWorkspace title={task.title} description="入职跟进"
    back={{ label: "返回待办中心", onClick: () => navigate("/todos") }}
    actions={<Button type="primary" onClick={() => navigate(`/hr/onboarding/${task.onboarding_id}`)}>查看入职清单</Button>}
    status={<EnumTag domain="todo" value={task.status} />} metadata={todoMetadata(task)} history={null} decision={null}>
    <Alert type="info" showIcon title="请在入职清单核对办理结果" />
  </ReviewWorkspace>;
  if ("training" in task) return <ProjectTrainingTodo task={task} navigate={navigate} reload={state.reload} />;
  if (task.type === "RECRUITMENT_REQUEST" && task.recruitment_request_id) {
    return <RecruitmentRequestDetail key={`${id}-${task.recruitment_request_id}`} id={task.recruitment_request_id} onBack={() => navigate("/todos")} onChanged={state.reload}
      todoTask={{ round: task.round, status: task.status, canReview: task.can_review, review: (version, decision, reason, idempotencyKey) => todoApi.review(id, version, decision === "APPROVED" ? "APPROVE" : "RETURN", reason, { idempotency_key: idempotencyKey }) }} />;
  }
  if ("renewal" in task) return <ContractRenewalTodo task={task} navigate={navigate} reload={state.reload} deny={state.deny} />;
  if ("attendance_month_change" in task) return <AttendanceMonthTodo task={task} navigate={navigate} reload={state.reload} />;
  if ("output_request" in task) return <OutputBackfillTodo task={task} navigate={navigate} reload={state.reload} deny={state.deny} />;
  if ("amendment" in task) return <ReviewWorkspace title={task.title} description="报价修改审核 · 通过后生效，原签单记录保留" back={{ label: "返回待办中心", onClick: () => navigate('/todos') }} actions={<Button onClick={() => navigate(`/quotations/${task.amendment.project_id}`)}>查看当前报价</Button>} status={<EnumTag domain="todo" value={task.status} />} metadata={todoMetadata(task)} stickyDecision decisionLayout={task.can_review ? "sidebar" : "summary"} historyExpanded={!task.can_review} history={<p>{task.amendment.review_reason || "暂无审核意见"}</p>} decision={<AmendmentDecision key={task.amendment.version} amendment={task.amendment} canReview={task.can_review} submitReview={body => todoApi.reviewAmendment(id, body)} onChanged={state.reload} onDenied={state.deny} />}><RoutingAssignment assignment={task} taskId={id} onSaved={state.reload} onDenied={state.deny} /><Alert type="info" showIcon title={task.amendment.status === "SUBMITTED" ? "待审核申请尚未改变当前有效报价。" : `此修改${amendmentStatus[task.amendment.status] ?? "已处理"}，原签单审核记录另行保留。`} /><ReviewFacts title="修改原因" fields={[{ key: "reason", label: "原因", value: task.amendment.reason, wide: true }]} /><AmendmentComparison before={task.amendment.before} after={task.amendment.after} history={task.amendment.history} /></ReviewWorkspace>;

  if (isAcceptance(task)) return <AcceptanceTodo task={task} navigate={navigate} reload={state.reload} deny={state.deny} />;
  if (!("application" in task || "quotation" in task)) return <PageState state="forbidden" />;
  const quotationTask = isQuotation(task);
  const child = !quotationTask && task.application?.project_type === "SUBPROJECT" ? task.application : undefined;
  const childSnapshot = !quotationTask && (task.application?.project_type ?? task.submitted_snapshot.project_type) === "SUBPROJECT";
  const canApprove = isQuotation(task) || task.application?.can_approve;
  const canReturn = isQuotation(task) || task.application?.can_return;
  const subjectVersion = isQuotation(task) ? task.quotation.version : task.application?.version ?? 0;
  const unified = !quotationTask && task.application?.initiation_source ? task.application : undefined;
  const changes = unified && reviewEdits?.version === subjectVersion ? reviewEdits.changes : {};
  const modified = Object.keys(changes).length > 0;
  const records = isQuotation(task) ? task.quotation.events.filter(event => ["APPROVE", "RETURN"].includes(event.action)).map(event => ({ round: task.round, decided_at: event.recorded_at, decision: event.action === "APPROVE" ? "APPROVED" : "RETURNED", reviewer_id: event.actor_id, reviewer_name: event.actor_name, reason: event.reason })) : task.application?.review_history ?? task.review_history ?? [];
  const review = (decision: "APPROVE" | "RETURN") => {
    if (!task.can_review || !(decision === "APPROVE" ? canApprove : canReturn) || mutation.pending) return;
    const reason = (form.getFieldValue("reason") ?? "").trim();
    if (decision === "RETURN" && !reason) {
      form.setFields([{ name: "reason", errors: ["请填写退回原因"] }]);
      return;
    }
    if (Array.isArray(changes.append_attachment_file_ids) && changes.append_attachment_file_ids.includes(0)) {
      form.setFields([{ name: "edit_reason", errors: ["请完成上传或移除失败附件"] }]);
      return;
    }
    const editReason = (form.getFieldValue("edit_reason") ?? "").trim();
    if (modified && !editReason) {
      form.setFields([{ name: "edit_reason", errors: ["请填写修改说明"] }]);
      return;
    }
    const edits = modified ? { business_changes: changes, edit_reason: editReason } : {};
    const content = JSON.stringify({ id, subjectVersion, decision, reason, edits });
    if (attempt.current?.content !== content) attempt.current = { content, key: createIdempotencyKey() };
    const revision = authorityRevision.current;
    void mutation.run(
      () => todoApi.review(id, subjectVersion, decision, reason, child || unified ? { idempotency_key: attempt.current!.key, ...edits } : {}),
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
            {modified && <Form.Item name="edit_reason" label="修改说明" required><Input.TextArea rows={3} maxLength={1000} /></Form.Item>}
            <Form.Item name="reason" label="处理原因" extra="退回时必填；通过时可填写审核意见。"><Input.TextArea showCount rows={4} maxLength={1000} /></Form.Item>
            <Space wrap>{canApprove && <Button type="primary" loading={mutation.pending} disabled={mutation.pending} onClick={() => review("APPROVE")}>{modified ? "保存修改并通过" : "通过并立项"}</Button>}{canReturn && <Button danger loading={mutation.pending} disabled={mutation.pending} onClick={() => review("RETURN")}>{modified ? "保存修改并退回" : "退回申请"}</Button>}</Space>
          </Form>
        </> : <ReadonlyDecision />}
    </>}>
    {task.can_review && task.status === "PENDING" && records.at(-1)?.decision === "RETURNED" && <Alert type="warning" showIcon title="最近一次退回意见" description={String(records.at(-1)?.reason || "未填写原因")} />}
    <RoutingAssignment assignment={task} taskId={id} onSaved={state.reload} onDenied={state.deny} />
    {unified && <InitiationReview key={unified.version} application={unified} pending={mutation.pending} changes={changes} onChanges={next => setReviewEdits({ version: subjectVersion, changes: next })} />}
    {childSnapshot && <><Descriptions bordered column={{ xs: 1, sm: 2 }} items={[{ key: "name", label: "子项目名称", children: String(task.submitted_snapshot.project_name ?? "—") }, { key: "pm", label: "子项目 PM", children: String(task.submitted_snapshot.pm_name ?? "—") }, ...(Number(task.submitted_snapshot.flow_revision ?? 1) >= 7 ? [] : [{ key: "method", label: "计价方式", children: String((task.submitted_snapshot.quotation as Record<string, unknown> | undefined)?.pricing_method ?? "—") }, { key: "price", label: "单价（CNY）", children: String((task.submitted_snapshot.quotation as Record<string, unknown> | undefined)?.unit_price ?? "—") }])]} /><SubprojectInheritance compact snapshot={{ ...task.submitted_snapshot, pm_name: undefined }} /><Typography.Paragraph type="secondary">由具备当前权限和数据范围的候选审核人处理，发起人不能自审。</Typography.Paragraph></>}

    {!childSnapshot && <SubmissionDetails snapshot={task.submitted_snapshot} quotation={quotationTask} />}
  </ReviewWorkspace>;
}

export default function TodoPage({ path, navigate, ...access }: TodoListProps & { path: string }) {
  const batchKey = new URLSearchParams(window.location.search).get("operation_batch");
  if (path === "/todos" && batchKey) return <Space orientation="vertical" style={{width:"100%"}}>
    <Button onClick={()=>navigate("/todos")}>返回待办中心</Button>
    <BusinessAudit source="MESSAGE" batchKey={batchKey}/>
  </Space>;
  if (path === "/todos") return <TodoList navigate={navigate} {...access} />;

  const match = /^\/todos\/(\d+)$/.exec(path);
  return match ? <TodoDetail key={match[1]} id={Number(match[1])} navigate={navigate} /> : <PageState state="forbidden" />;
}
